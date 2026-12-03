"""Verify common-cycle publication and failure retention without network."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('collector',Path(__file__).resolve().parents[1]/'scripts/update_reanalyzer.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class RegionalTests(unittest.TestCase):
 def fake(self,url,headers=None):
  if '/dates/' in url:
   dates=['2026-10-28-00z']
   if 'na-lc' in url:dates+=['2026-10-28-06z']
   return json.dumps(dates).encode(),{}
  if url.endswith('/flist.json'):
   d,v=url.split('/')[-3:-1]
   return json.dumps([f'gfs_{d}_{v}_2026102800_000.png']).encode(),{}
  return b'verified map payload',{}
 def test_common_cycle_and_failed_refresh(self):
  with tempfile.TemporaryDirectory() as t,patch.object(m,'ROOT',Path(t)),patch.object(m,'get',self.fake),patch.object(m,'png_valid',return_value=(1024,789)):
   rows=m.regional_context({},'now')
   current=[r for r in rows if r['status']=='current']
   self.assertEqual(len(current),10)
   self.assertEqual({r['valid_time'] for r in current},{'2026-10-28T00:00:00+00:00'})
   self.assertEqual({r['lead_hours'] for r in current},{0})
   with patch.object(m,'get',side_effect=ValueError('partial source failure')):
    retained=m.regional_context({'atmosphere':{'maps':rows}},'later')
    self.assertEqual(sum(r['status']=='retained' for r in retained),9)
    self.assertEqual({r['sha256'] for r in retained if r['status']=='retained'},{r['sha256'] for r in current})
    initial=m.regional_context({},'later')
    self.assertFalse(any(r.get('path') for r in initial))

   original=set(Path(t).rglob('*.png'))
   def partial(url,headers=None):
    if url.endswith('.png'):
     if '/natlan-ced/gph500-anomsd/' in url:
      raise ValueError('one field failed')
     return b'changed map payload',{}
    return self.fake(url,headers)
   with patch.object(m,'get',partial):
    m.regional_context({'atmosphere':{'maps':rows}},'later')
   self.assertEqual(set(Path(t).rglob('*.png')),original)

 def test_keeps_two_rollback_sets_and_unrelated_images(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);out=root/'data/reanalyzer';maps=out/'maps';maps.mkdir(parents=True)
   def cycle(day):
    valid=f'2026-10-{day}T00:00:00+00:00';rows=[]
    for domain,field in sorted(m.REGIONAL_KEYS|{m.REGIONAL_JET}):
     contents=f'{day}/{domain}/{field}'.encode();digest=m.sha(contents)
     path=maps/f'gfs_{domain}_{field}_{digest[:16]}.png';path.write_bytes(contents)
     rows.append(dict(domain=domain,variable=field,path=path.relative_to(root).as_posix(),sha256=digest,
      alignment_policy='common-regional-f000-v1',status='current',initialization_time=valid,valid_time=valid,lead_hours=0))
    return {'atmosphere':{'maps':rows}}
   first,second,third,fourth=[cycle(day) for day in (25,26,27,28)]
   unrelated=maps/'gfs_global_pwtr.png';unrelated.write_bytes(b'public global field')
   unsupported=maps/'gfs_pacific_ws250-mslp_1234567890abcdef.png';unsupported.write_bytes(b'outside collector ownership')
   manifest=out/'manifest.json'
   with patch.object(m,'ROOT',root),patch.object(m,'OUT',out):
    self.assertEqual(m.publish_manifest(manifest,fourth,fourth,[third,second,first])[0],10)
    rollbacks=json.loads((out/'regional_rollback.json').read_text())
    self.assertEqual([x['initialization_time'][8:10] for x in rollbacks],['27','26'])
    self.assertEqual(m.publish_manifest(manifest,fourth,fourth),(0,0))
    stale=cycle(29);stale['atmosphere']['maps'][0]['status']='retained'
    self.assertEqual(m.publish_manifest(manifest,fourth,stale),(0,0))
   self.assertTrue(unrelated.exists())
   self.assertTrue(unsupported.exists())
   self.assertEqual(len(list(maps.glob('*.png'))),42)
if __name__=='__main__':unittest.main()
