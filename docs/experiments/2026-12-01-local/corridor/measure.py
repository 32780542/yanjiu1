"""Offline geometry and crossing accounting using all vehicles in the cohort."""
from collections import Counter
from math import floor

from lane_assignment import solve_lanes
from noa import native_rules as r
from policy import balanced

POINTS = ('initial','upstream','middle','expanded')
STAGES = ('form','contract','expand')


def physical_lane(y, previous, index):
    z = y / r.LANE_WIDTH
    if abs(z-round(z)) < 1e-6:
        return index if previous is None else previous
    return floor(z)


def geometry(cars, lanes):
    n = len(cars)
    populations = tuple(sum(c['lane'] == j for c in cars.values()) for j in range(3))
    d = r.desired_spacing(sum(c['v'] for c in cars.values())/n)
    def fit(phase):
        origins = []
        for lane in range(3):
            positions = sorted((c['x'] for c in cars.values() if c['lane'] == lane), reverse=True)
            origins += [x+(i+phase[lane])*d for i,x in enumerate(positions)]
        center = sum(origins)/n
        return max(abs(x-center) for x in origins)
    error = fit((0,.5,0))
    if lanes == 2:
        error = min(error, fit((.5,0,.5)))
    spread = max(c['v'] for c in cars.values()) - min(c['v'] for c in cars.values())
    lateral = max(abs(c['y']-(c['lane']+.5)*r.LANE_WIDTH) for c in cars.values())
    target = balanced(n, lanes) + (0,)*(3-lanes)
    good = populations == target and error <= 2 and spread <= 1 and lateral <= .1
    return dict(counts=populations, target=target, fit_max_error_m=round(error,4),
                speed_range_mps=round(spread,4), max_lateral_error_m=round(lateral,4), instant_good=good)


class Recorder:
    def __init__(self, ids, starts_at_preview=False):
        self.ids = tuple(sorted(ids))
        self.starts_at_preview = starts_at_preview
        self.snapshots, self.events, self.previous, self.connectors = {}, [], {}, []
        self.runs = Counter()
        self.first_stable = {}
        self.max_world_lane_error = 0.
        self.max_world_x_error = 0.
        self.max_step_x = 0.
        self.max_step_y = 0.

    def tick(self, time, cars):
        for k,c in cars.items():
            prev = self.previous.get(k)
            lane = physical_lane(c['y'], None if prev is None else prev['lane'], c['index'])
            c['lane'] = lane
            self.max_world_lane_error = max(self.max_world_lane_error, abs(c['y']-c['lane_y']))
            self.max_world_x_error = max(self.max_world_x_error, abs(c['x']-c['lane_x']))
            if prev is not None:
                self.max_step_x = max(self.max_step_x, abs(prev['x']-c['x']))
                self.max_step_y = max(self.max_step_y, abs(prev['y']-c['y']))
                if lane != prev['lane']:
                    self.events.append(dict(t=time,id=k,old=prev['lane'],new=lane,
                                            x=c['x'],y=c['y'],edge=c['edge']))
                if c['edge'] != prev['edge']:
                    self.connectors.append(dict(t=time,id=k,old=prev['edge'],new=c['edge'],
                        dx=round(c['x']-prev['x'],4),dy=round(c['y']-prev['y'],4),
                        old_lane=prev['lane'],new_lane=lane))
        self.previous = cars
        if len(cars) != len(self.ids):
            return
        lead = max(c['x'] for c in cars.values())
        same = {c['edge'] for c in cars.values()}
        stage, lanes = ('form',3) if lead < 1250 else (('contract',2) if lead < 2050 else ('expand',3))
        g = geometry(cars,lanes)
        expected_edge = {'form':'up','contract':'neck','expand':'out'}[stage]
        self.runs[stage] = self.runs[stage]+1 if same == {expected_edge} and g['instant_good'] else 0
        if self.runs[stage] >= 11:
            self.first_stable.setdefault(stage,round(time-1.,1))
        name = None
        if 'initial' not in self.snapshots:
            name, lanes = 'initial',3
        elif 'upstream' not in self.snapshots and lead >= 1245:
            name, lanes = 'upstream',3
        elif 'middle' not in self.snapshots and lead >= 2045:
            name, lanes = 'middle',2
        elif 'expanded' not in self.snapshots and lead >= 3120:
            name, lanes = 'expanded',3
        if name:
            self.snapshots[name] = dict(t=time, cars=cars, geometry=geometry(cars,lanes),
                                        preceding_good_seconds=max(0,self.runs[stage]-1)*.1)
            if name == 'initial' and self.starts_at_preview:
                self.snapshots['upstream'] = self.snapshots['initial']

    def summarize(self):
        phases = {}
        for a,b,label in zip(POINTS,POINTS[1:],STAGES):
            if self.starts_at_preview and label == 'form':
                continue
            if b not in self.snapshots or a not in self.snapshots:
                continue
            start,end = self.snapshots[a], self.snapshots[b]
            source = tuple(start['cars'][k]['lane'] for k in self.ids)
            target = end['geometry']['target']
            required = solve_lanes(source,target)
            attained = end['geometry']['counts']
            observed = solve_lanes(source,attained)
            counts = dict.fromkeys(self.ids,0)
            for e in self.events:
                if start['t'] < e['t'] <= end['t']:
                    counts[e['id']] += abs(e['new']-e['old'])
            actual = sum(counts.values())
            phases[label] = dict(actual=actual, by_car=counts, actual_max=max(counts.values()),
                actual_repeaters=sum(v >= 2 for v in counts.values()),
                required_min=required.total, required_min_max=required.maximum,
                required_min_repeaters=required.repeaters, attained_min=observed.total,
                excess_if_target_met=actual-required.total if target == attained else None,
                realized_endpoint_excess=actual-observed.total)
        return dict(snapshots=self.snapshots, phases=phases, crossings=self.events,
                    first_1s_shape=self.first_stable, connectors=self.connectors,
                    max_world_vs_lane_m=[self.max_world_x_error,self.max_world_lane_error],
                    max_per_step_dx_dy_m=[self.max_step_x,self.max_step_y])
