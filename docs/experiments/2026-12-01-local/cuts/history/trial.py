"""Run one candidate in the unchanged 3->2->3 corridor, without writing to it."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
CUTS = HERE.parent
CORRIDOR = CUTS.parent/'corridor'
sys.path.insert(0,str(CORRIDOR))
import run as road_run
from history_policy import Memory, decide
from preview import PreviewMemory, decide_preview


def run(case, seed, output, mode='history'):
    memories = []
    def create():
        memory = PreviewMemory() if mode == 'preview' else Memory()
        memories.append(memory)
        return memory
    # Bind factories in this isolated process. No changes to corridor sources.
    if mode != 'reference':
        road_run.Own, road_run.matched = create, (decide_preview if mode=='preview' else decide)
    with TemporaryDirectory(dir=HERE, prefix='work_') as temp:
        directory = Path(temp)/'run'
        label = dict(reference='geometry',history='geometry_private_history',
                     preview='geometry_history_preview')[mode]
        result = road_run.run(label,case,seed,directory)
        audit = [dict(forgotten=m.sight.forgotten, ambiguous=m.sight.ambiguous,
                      observed_crossings=m.sight.seen_crossings, fits=m.fit_records,
                      opening=getattr(m,'preview_record',None),
                      cancelled_t=getattr(m,'preview_invalidated',None)) for m in memories]
        (directory/'local_fits.json').write_text(json.dumps(audit,indent=1),encoding='utf-8')
        output.parent.mkdir(parents=True,exist_ok=True)
        with ZipFile(output,'x',compression=ZIP_DEFLATED) as archive:
            for name in ('result.json','samples.csv.gz','input.json','local_fits.json','sumo.log',
                         'corridor.net.xml','native.rou.xml'):
                archive.write(directory/name,name)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=('222','late222','late006'))
    parser.add_argument('seed', type=int)
    parser.add_argument('output', type=Path)
    parser.add_argument('--mode', choices=('history','preview','reference'), default='history')
    options = parser.parse_args()
    run(options.case, options.seed, options.output, options.mode)
