from _trial import *
for j in range(240):
 k,q,a=probe(5*j+1)
 r=trial(q,code,cp)
 print(j,a,repr(r),a==r,flush=True)
