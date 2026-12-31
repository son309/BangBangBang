"""Generate the explicit MVP sidecar; no database seed or player rows are changed."""
import copy, hashlib, json, xml.etree.ElementTree as ET
import cairosvg
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
TANK=10000901; EXTERNAL=9901
IDS={363100:990100,363201:990201,363301:990301,363101:990101,363401:990401}
NAMES={990100:('Cú đấm tốc độ','Đánh gần mục tiêu trong hướng ngắm.'),990201:('Bứt tốc','Lao tối đa 340 đơn vị, gây 150% công vật lý trên đường đi. Hồi 7 giây.'),990301:('Ý chí bảo vệ','Lá chắn bằng 18% máu tối đa trong 4 giây. Hồi 12 giây.'),990101:('Chạy hết sức','Tank cận chiến cơ động, máu thấp hơn tank phòng ngự.'),990401:('Toàn lực','6 giây: tăng 50% tốc độ di chuyển và 40% tốc độ đánh. Hồi 22 giây.')}
def rows(name):
 return [{e.tag:e.text or '' for e in entry} for entry in ET.parse(ROOT/'data/xmlpack'/name).iter('entry')]
def save(path,value):
 (ROOT/path).write_text((json.dumps(value,ensure_ascii=False,indent=2) if path=='server/normal_shop_catalog.json' else json.dumps(value,ensure_ascii=False,separators=(',',':')))+'\n')
def skills(row):
 for k,v in list(row.items()):
  if k in ('nBullet','nSkill1','nSkill2','nSkill3','nSkill4','nSkill5') and v.isdigit() and int(v) in IDS:row[k]=str(IDS[int(v)])
 return row
out={}
for table in ['TankBase','TankUp','TankStrengthen']:
 filename=table+'Template_table.xml'; result=[]
 for row in rows(filename):
  if row.get('nTankId')!='10000001':continue
  row=skills(dict(row));row['nTankId']=str(TANK)
  if table=='TankBase':row.update(szName='Okarun · MVP',szDesc='Tốc độ / cận chiến / biến hình',nLvLimit='1')
  if table=='TankUp':
   row.update(iHp=str(round(int(row['iHp'])*.84)),iSpeed='205',iFireInterv='650',nFireRange='180',iExternalId=str(EXTERNAL))
   for key in list(row):
    if 'external' in key.lower():row[key]=str(EXTERNAL)
  result.append(row)
 out[filename]=result
out['SkillTemplate_table.xml']=[]
for old,new in IDS.items():
 row=next(dict(r) for r in rows('SkillTemplate_table.xml') if r['nId']==str(old))
 row.update(nId=str(new),szSkillName=NAMES[new][0],szSkillDesc=NAMES[new][1],szName=NAMES[new][0],szDesc=NAMES[new][1],iStackCount='-1',iCoolTime=str({990201:7000,990301:12000,990401:22000}.get(new,650)),iSpellRange='180' if new==990100 else '340',iRange='180' if new==990100 else '340',iRangeLimit='0',iSType='0' if new in (990101,990301,990401) else '1',fCondition='1',fEffect='0',iBulletEffectId='0',iSelectLimit='0')
 for key in list(row):
  if key.lower().startswith('sz') and any(t in key.lower() for t in ('swf','sound','mp3','icon','movie')):row[key]=''
 out['SkillTemplate_table.xml'].append(row)
buff=next(dict(r) for r in rows('BuffTemplate_table.xml') if r['nBuffId']=='363102')
buff.update(nBuffId='990302',iPersistTime='4000',szBuffName='Ý chí bảo vệ',szBuffDesc='Lá chắn MVP',szBuffSwf='',szBuffIcon='',nRemoveEffect='0',szExtends='')
burst=dict(buff);burst.update(nBuffId='990402',nEffectType='0',iPersistTime='6000',szBuffName='Toàn lực',szBuffDesc='Biến hình trong 6 giây')
out['BuffTemplate_table.xml']=[buff,burst]
save('server/okarun_templates.json',out)
g=json.loads((ROOT/'www/html5/m8_garage_catalog.json').read_text());patch={'tankId':TANK,'externalId':EXTERNAL,'name':'Okarun · MVP','skills':{str(k):{'id':k,'name':v[0],'description':v[1]} for k,v in NAMES.items()},'tables':out,'garage':{'tanks':{},'levels':{},'strengthening':{}}}
base=copy.deepcopy(g['tanks']['10000001']);base.update(tankId=TANK,name=patch['name'],nativeName=patch['name'],description='Tốc độ / cận chiến / biến hình',nativeDescription='Tank MVP lấy cảm hứng từ Okarun trong Dandadan.',nativeRole='Cận chiến · Cơ động',sortValue=9999,skills={k:IDS.get(v,v) for k,v in base['skills'].items()});patch['garage']['tanks'][str(TANK)]=base
for key in ('levels','strengthening'):
 for ident,value in g.get(key,{}).items():
  if not ident.startswith('10000001:'):continue
  row=copy.deepcopy(value);row['tankId']=TANK
  if key=='levels':
   row['externalId']=EXTERNAL;row['stats'].update(iHp=round(row['stats']['iHp']*.84),iSpeed=205,iFireInterv=650,nFireRange=180)
  patch['garage'][key][ident.replace('10000001:',str(TANK)+':',1)]=row
svg='''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" rx="34" fill="#121625"/><path d="M17 151L175 46M12 166L149 70" stroke="#e64059" stroke-width="8" opacity=".6"/><path d="M56 155L66 105 130 99 148 158 113 178 77 174Z" fill="#252b3a" stroke="#e64059" stroke-width="5"/><path d="M57 68L69 35 79 48 93 20 104 39 125 21 128 46 151 42 144 78Z" fill="#e9edf3"/><path d="M61 72Q100 49 143 72L134 114 70 116Z" fill="#f2e8dd"/><path d="M66 88L138 81 134 114 72 119Z" fill="#222635"/><path d="M76 97L127 92 122 103 80 108Z" fill="#fafafa"/><path d="M83 97L84 106M96 96L97 105M110 94L111 103" stroke="#252b3a" stroke-width="3"/><path d="M73 76L91 74M112 71L131 70" stroke="#f0445d" stroke-width="5"/><path d="M61 122L42 144M142 118L161 130" stroke="#e64059" stroke-width="12" stroke-linecap="round"/></svg>'''
(ROOT/'www/html5/okarun.svg').write_text(svg)
cairosvg.svg2png(bytestring=svg.encode(),write_to=str(ROOT/'www/html5/okarun.png'),output_width=200,output_height=200)
icon=(ROOT/'www/html5/okarun.png').read_bytes()
cairosvg.svg2png(bytestring=svg.encode(),write_to=str(ROOT/'www/html5/okarun_micro.png'),output_width=24,output_height=24)
for key,filename,size in [('icon','okarun.png',200),('microIcon','okarun_micro.png',24)]:
 raw=(ROOT/'www/html5'/filename).read_bytes();patch[key]=dict(url='/html5/'+filename,logical='mvp/'+filename,width=size,height=size,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
save('www/html5/okarun_catalog.json',patch)
c=json.loads((ROOT/'server/normal_shop_catalog.json').read_text());reward=copy.deepcopy(c['rewards']['tank:10000001']);reward.update(key='tank:'+str(TANK),id=TANK,name=patch['name']);c['rewards'][reward['key']]=reward
offer=copy.deepcopy(next(o for o in c['offers'] if o['grantKind']=='tank'));offer.update(goodsId=99000901,itemId=TANK,name=patch['name'],description='MVP · Lao nhanh, lá chắn, biến hình 6 giây',icon={'url':'/html5/okarun.png','width':200,'height':200,'sha256':hashlib.sha256(icon).hexdigest()},payments=[{'key':'primary','coinType':2,'price':1000,'quantity':1}],canUseGift=False);c['offers']=[o for o in c['offers'] if o['goodsId']!=offer['goodsId']]+[offer]
c.pop('revision',None);c['revision']=hashlib.sha256(json.dumps(c,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest();save('server/normal_shop_catalog.json',c)
