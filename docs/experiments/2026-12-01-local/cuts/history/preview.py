"""Compute an opening assignment on first sight and execute after entering it."""
from history_policy import Memory, fit_history, policy


class PreviewMemory(Memory):
    def __init__(self):
        super().__init__()
        self.preview = None
        self.preview_seen = False
        self.preview_record = None
        self.preview_invalidated = None

    def observe_opening(self, ego, peers, road):
        group = sorted(policy.r._local_group(ego, peers), key=lambda c: (-c.x,c.y,c.speed))
        visible = {c.track for c in group}
        if self.preview is not None and set(self.preview) != visible:
            self.preview = None
            self.preview_invalidated = ego.time
        if self.preview_seen or road.opening_distance is None:
            return
        self.preview_seen = True
        # This road observation reports a single new outer lane; only the local
        # road signal at this car can trigger a fit with this extra lane.
        q = policy.balanced(len(group),road.lanes_here+1)
        source = tuple(c.lane for c in group)
        x = tuple(c.x-ego.x for c in group)
        h = tuple(self.sight.last[c.track].burden for c in group)
        d = policy.r.desired_spacing(sum(c.speed for c in group)/len(group))
        dest, offsets = fit_history(source, x, q, d, h)
        self.preview = {c.track: (b,k) for c,b,k in zip(group,dest,offsets)}
        self.preview_record = dict(t=ego.time, lanes_here=road.lanes_here,
                                   distance=road.opening_distance, quotas=q,
                                   sources=source, history=h, targets=dest,
                                   own_row=next(i for i,c in enumerate(group) if c.track==0))

    def fit(self, sources, positions, quotas, spacing):
        # Continue the unmodified two-lane shape control until ego enters the
        # wider pavement. A disappearing contact will have invalidated preview.
        if self.preview and len(quotas)==3:
            ordered = sorted(self.origins, key=lambda i: (-self.origins[i][1], *self.origins[i][2:]))
            if set(ordered)==set(self.preview):
                return tuple(self.preview[i][0] for i in ordered), tuple(self.preview[i][1] for i in ordered)
        return super().fit(sources, positions, quotas, spacing)


def decide_preview(ego, peers, own, road, *, use_gap=False, geometry=True):
    ego, peers = own.sight.observe(ego, peers)
    own.observe_opening(ego, peers, road)
    return own.command(ego, peers, road)
