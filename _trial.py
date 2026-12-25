from _pilot import *
def trial(q,sys,pairs):
 messages=[dict(role='system',content=sys)]
 for x,y in pairs:
  messages.extend([dict(role='user',content=x),dict(role='assistant',content=y)])
 messages.append(dict(role='user',content=q))
 d=dict(model='qwen2.5-coder-3b-instruct-generic-gpu:2',temperature=0,max_tokens=12,messages=messages)
 c.request('POST','/v1/chat/completions',json.dumps(d),{'Content-Type':'application/json'})
 return json.load(c.getresponse())['choices'][0]['message']['content'].strip()
cp=[(f'What does Python print({x} % 5) output?',str(x%5)) for x in [71,304,129,623,32,1005,940,1826,357,1538]]
ep=[(f'Return the last ID in this list: {x}.',x.split(', ')[-1]) for x in ['17, 52, 21','252, 806, 417','1856, 2367, 1029','713, 920, 672']]
if __name__=='__main__':
 for j in range(15):
  for i,s,p in [(1,code,cp),(4,ext,ep)]:
   k,q,a=probe(j*80+i)
   print(q,a,repr(trial(q,s,p)),flush=True)
