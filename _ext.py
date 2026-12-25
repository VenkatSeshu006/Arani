from _trial import *
extract='Return ONLY the THIRD number. Ignore the first and second numbers. Copy all digits immediately before the period.'
examples=[(f'Return the last ID in this list: {x}.',x.split(', ')[-1]) for x in ['47, 59, 42','352, 356, 351','1856, 1867, 1859','713, 720, 712','891, 899, 897','1301, 1309, 1302','159, 167, 151']]
if __name__=='__main__':
 for j in range(240):
  k,q,a=probe(5*((j*23)%240)+4)
  r=trial(q,extract,examples)
  print(j,a,repr(r),a==r,flush=True)
