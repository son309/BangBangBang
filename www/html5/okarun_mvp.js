// Original, intentionally simple MVP art and explicitly authored combat bindings.
import {visualPosition} from './combat_state.js';
export const OKARUN_ID=10000901,OKARUN_EXTERNAL=9901;
export const OKARUN_SELECTION=new Map([[990100,1],[990201,1],[990301,0],[990401,0]]);
let loading;
export function loadOkarun(){return loading||=(async()=>{const r=await fetch('./okarun_catalog.json');if(!r.ok)throw new Error('Không tải được tank Okarun MVP.');return r.json();})().catch(e=>{loading=null;throw e;});}
const typed=row=>Object.fromEntries(Object.entries(row).map(([k,v])=>[k,v===''?null:typeof v==='string'&&/^-?\d+(\.\d+)?$/.test(v)?Number(v):v]));
export async function installOkarunBattle(catalog){
 const extra=await loadOkarun();if(catalog.tanks[OKARUN_ID])throw new Error('Trùng mã tank MVP.');
 const base=typed(extra.tables['TankBaseTemplate_table.xml'][0]);
 catalog.tanks[OKARUN_ID]={...structuredClone(catalog.tanks[10000001]),tankId:OKARUN_ID,name:extra.name,base,hudIcon:extra.microIcon,baseExternalByLevel:Object.fromEntries([1,2,3,4,5,6].map(i=>[i,OKARUN_EXTERNAL])),botExternalByLevel:Object.fromEntries([1,2,3,4,5,6].map(i=>[i,OKARUN_EXTERNAL]))};
 catalog.appearances[OKARUN_EXTERNAL]={...structuredClone(catalog.appearances[123]),externalId:OKARUN_EXTERNAL,engine:null};
 (catalog.dependencyManifests.runtime.appearance||={})[OKARUN_EXTERNAL]={logicalResources:[]};
 const dependency={tankId:OKARUN_ID,externalId:OKARUN_EXTERNAL,kind:'mvp',nativeSupport:'ready',logicalResources:[],typedIds:{skill:[990100,990201,990301,990401],buff:[990302],appearance:[OKARUN_EXTERNAL]}};
 catalog.dependencyManifests.tanks[OKARUN_ID]={baseByExternal:{[OKARUN_EXTERNAL]:dependency},skins:{}};
 for(const row of extra.tables['SkillTemplate_table.xml']){
  const skill={...typed(row),resources:{},exhibitIds:[],iReadyTime:0,iMpCost:0};catalog.skills[row.nId]=skill;
  (catalog.dependencyManifests.runtime.skill||={})[row.nId]={logicalResources:[]};
 }
 for(const row of extra.tables['BuffTemplate_table.xml']){catalog.buffs[row.nBuffId]={...typed(row),resources:{}};(catalog.dependencyManifests.runtime.buff||={})[row.nBuffId]={logicalResources:[]};}
 return catalog;
}
export async function installOkarunMenus(assets){
 const extra=await loadOkarun();assets.resources.set('mvp/okarun.png',extra.icon);for(const key of ['tanks','levels','strengthening'])Object.assign(assets.garage[key]||={},extra.garage[key]);
 for(const [id,skill]of Object.entries(extra.skills))assets.garage.skills[`${id}:1`]={skillId:Number(id),level:1,name:skill.name,description:skill.description,description2:skill.description,icon:'mvp/okarun.png',cooldownMs:{990201:7000,990301:12000,990401:22000}[id]||650,mpCost:0};
}
export async function installOkarunHud(hud){
 const extra=await loadOkarun();(hud.resources||={})['mvp/okarun.png']=extra.icon;
 hud.portraits[OKARUN_EXTERNAL]={asset:extra.icon,bitmapOffset:[0,0]};
 for(const id of Object.keys(extra.skills))hud.skills[id]={nId:Number(id),logical:'mvp/okarun.png'};
 return hud;
}
export function okarunPortrait(document,size=200,className=''){
 const img=document.createElement('img');img.src='/html5/okarun.svg';img.alt='Okarun · MVP';img.className=className;img.width=size;img.height=size;img.style.objectFit='contain';return img;
}
export function drawOkarun(view,actor,state,now){
 if(Number(actor.tankId)!==OKARUN_ID)return false;
 const pos=visualPosition(actor,now),screen=view.screenPoint(pos.x,pos.y),c=view.context;
 const buffs=Object.values(actor.buffs||{}),burst=buffs.some(b=>Number(b.templateId)===990402);
 view.positions.set(actor.objectId,{...pos,bodyAngle:0,cannonAngle:0,externalId:OKARUN_EXTERNAL});
 c.save();c.translate(screen.x,screen.y);c.scale(view.camera.zoom,view.camera.zoom);
 c.globalAlpha=actor.dead ? .45 : 1;
 if(pos.moving||burst){c.strokeStyle=burst?'#fc4468':'#fff';c.lineWidth=burst?5:3;for(let i=0;i<3;i++){c.beginPath();c.moveTo(-47-i*10,-5+i*12);c.lineTo(-12-i*10,-8+i*12);c.stroke();}}
 c.fillStyle='#0008';c.beginPath();c.ellipse(0,22,31,12,0,0,Math.PI*2);c.fill();
 if(burst){c.strokeStyle='#ff4965';c.lineWidth=3;c.beginPath();c.arc(0,0,42+Math.sin(now/80)*3,0,Math.PI*2);c.stroke();}
 c.fillStyle='#242a39';c.strokeStyle='#ed405b';c.lineWidth=3;c.beginPath();c.moveTo(-21,4);c.lineTo(20,0);c.lineTo(27,30);c.lineTo(-25,30);c.closePath();c.fill();c.stroke();
 c.fillStyle='#eceff4';c.beginPath();c.moveTo(-24,-10);c.lineTo(-18,-32);c.lineTo(-7,-21);c.lineTo(1,-40);c.lineTo(11,-23);c.lineTo(25,-29);c.lineTo(23,-8);c.closePath();c.fill();
 c.fillStyle='#e9ddd4';c.fillRect(-21,-12,43,24);c.fillStyle='#191e2d';c.fillRect(-22,-1,44,17);
 c.strokeStyle='#ff405f';c.lineWidth=4;c.beginPath();c.moveTo(-16,-7);c.lineTo(-4,-8);c.moveTo(7,-9);c.lineTo(18,-10);c.stroke();
 c.fillStyle='#fff';c.fillRect(-16,4,32,5);
 const strike=actor.lastSkillAim;
 if(Number(strike?.skillId)===990100&&now-strike.receivedAt>=0&&now-strike.receivedAt<180){c.save();c.rotate(Math.atan2(strike.y-pos.y,strike.x-pos.x));c.strokeStyle='#ffddb6';c.lineWidth=5;c.beginPath();c.arc(0,0,66,-.55,.55);c.stroke();c.fillStyle='#f4ecdf';c.beginPath();c.arc(62,0,10,0,Math.PI*2);c.fill();c.restore();}
 if(buffs.some(b=>Number(b.templateId)===990302)){c.strokeStyle='#80e8ff';c.lineWidth=3;c.beginPath();c.arc(0,0,45,0,Math.PI*2);c.stroke();}
 c.restore();if(view.roboActive)view.roboWorld.drawActor(actor,state,now);return true;
}
