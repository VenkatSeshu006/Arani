from _trial import *
from core.numeric_prompts import numeric_messages
with open('_clean.log','w') as f:
 for j in range(240):
  k,q,a=probe(5*((j*23)%240)+1)
  s,m=numeric_messages(q)
  r=trial(q,s,[(x['content'],y['content']) for x,y in zip(m[::2],m[1::2])])
  print(j,a,repr(r),a==r,file=f,flush=True)
