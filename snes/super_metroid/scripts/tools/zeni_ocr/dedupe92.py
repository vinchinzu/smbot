import glob, numpy as np
from PIL import Image
files = sorted(glob.glob('strip/s_*.png'))
prev=None; keep=[]
for i,f in enumerate(files):
    a=np.asarray(Image.open(f))[:,:]>225
    if prev is None or (a^prev).sum()>40:
        keep.append((i,f)); prev=a
print(len(keep))
open('keep.txt','w').write('\n'.join(f"{i} {f}" for i,f in keep))
