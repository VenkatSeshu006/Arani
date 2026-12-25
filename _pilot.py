import http.client,json
from tests.acceptance.local_soak import probe
c=http.client.HTTPConnection('127.0.0.1',50099,timeout=60)
def ask(q,sys):
 d=dict(model='qwen2.5-coder-3b-instruct-generic-gpu:2',temperature=0,max_tokens=12,messages=[dict(role='system',content=sys),dict(role='user',content=q)])
 c.request('POST','/v1/chat/completions',json.dumps(d),{'Content-Type':'application/json'})
 return json.load(c.getresponse())['choices'][0]['message']['content'].strip()
code='You are a Python interpreter. Output only the single digit printed. For modulo 5 use ONLY the last digit of the dividend. Last digit to remainder: 0->0, 1->1, 2->2, 3->3, 4->4, 5->0, 6->1, 7->2, 8->3, 9->4. No explanation.'
ext='Copy only the final number after the last comma. No punctuation. Example: 77, 99, 83. Answer: 83'
if __name__=='__main__':
 for j in range(10):
  for i,s in [(1,code),(4,ext)]:
   k,q,a=probe(j*115+i)
   print(q,a,repr(ask(q,s)),flush=True)
