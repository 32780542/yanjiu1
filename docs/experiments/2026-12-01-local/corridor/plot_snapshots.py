"""Draw a physical cohort from SUMO world coordinates in the evidence archive."""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Rectangle

HERE = Path(__file__).resolve().parent
COLORS = ('#0072B2','#D55E00','#009E73','#CC79A7','#7651A6','#946014')


def plot(source,out):
    font = Path('C:/Windows/Fonts/msyh.ttc')
    if font.is_file():
        font_manager.fontManager.addfont(str(font))
        mpl.rcParams['font.family'] = font_manager.FontProperties(fname=font).get_name()
    else:
        mpl.rcParams['font.family'] = ['Noto Sans CJK SC','sans-serif']
    mpl.rcParams.update({'axes.unicode_minus':False,'font.size':10,'svg.fonttype':'path'})
    if source.is_file():
        with ZipFile(source) as z:
            d = json.loads(z.read('006_20_geometry/result.json'))
    else:
        d = json.loads((source/'006_20_geometry'/'result.json').read_text())
    fig,axes=plt.subplots(4,1,figsize=(8,6.7),sharex=True)
    fig.subplots_adjust(left=.10,right=.97,bottom=.12,top=.9,hspace=.65)
    labels = ('起始 · 六车均在道 2','收缩预警前 · 上游三道形成','扩道预警前 · 两道收缩完成','扩道后 · 三道重新形成')
    for ax,(name,s),title in zip(axes,d['snapshots'].items(),labels):
        front = max(c['x'] for c in s['cars'].values())
        n = 2 if name=='middle' else 3
        ax.set_facecolor('#F1F4F5')
        if n == 2:
            ax.axhspan(6.6,9.9,color='#D1D5D6')
        for j in range(n+1):
            ax.axhline(3.3*j,color='#708285',lw=.7,ls='-' if j in (0,n) else '--')
        for k,c in s['cars'].items():
            index = int(k[3:])
            x,y = c['x']-front,c['y']
            ax.add_patch(Rectangle((x-4,y-.9),4,1.8,color=COLORS[index]))
            ax.text(x-2,y,str(index),ha='center',va='center',fontsize=8,color='white',weight='bold')
        ax.set(xlim=(-100,5),ylim=(0,9.9),yticks=[1.65,4.95,8.25],yticklabels=['道 0','道 1','道 2'])
        ax.set_title(title,loc='left',fontsize=11,weight='bold',pad=4)
        ax.set_title(f"{s['t']:.1f} s    领车 x = {front:.0f} m",loc='right',fontsize=9,pad=4)
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0)
    fig.suptitle('同一批六辆车的物理位置',fontsize=17,weight='bold',x=.1,ha='left',y=.982)
    axes[-1].set_xlabel('相对领车车头的纵向位置（m）    行驶方向向右')
    fig.text(.1,.015,'SUMO 1.27.1   ·   局部几何匹配，种子 20   ·   编号仅用于事后追踪，矩形长 4 m、宽 1.8 m。',fontsize=9)
    for suffix in ('.png','.svg'):
        fig.savefig(out.with_suffix(suffix),dpi=300)
    plt.close(fig)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=HERE/'data'/'raw.zip')
    p.add_argument('--out',type=Path,default=HERE/'snapshots')
    args=p.parse_args()
    plot(args.source,args.out)
