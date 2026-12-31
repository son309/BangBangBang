import test from 'node:test';
import assert from 'node:assert/strict';
import {runNormalShopDialog as run} from '../www/html5/m81345_shop_ui.js';
import {M82MenuAudio} from '../www/html5/m82_menu_audio.js';
function fixture(overrides={}){
 const calls=[];
 const goods={goodsId:99000901,itemId:10000901,maxCount:5,payments:[{key:'primary',coinType:2,price:1000,quantity:1}]};
 const value={mode:'buy',goods,payment:'primary',quantity:1,epoch:1,generation:1,identity:'test',stage:'choose'};
 const quote={kind:'buy',goods_id:goods.goodsId,item_id:goods.itemId,payment:'primary',coin_type:2,unit_price:1000,total_price:1000,quantity:1};
 const ui={epoch:1,identity:'test',confirmation:value,snapshot:{phase:'ready',play:{phase:'lobby'}},render(){},client:{generation:1,
 async prepareShop(intent){calls.push(['prepare',intent]);return {quote};},async applyShop(preview){calls.push(['apply',preview]);return {status:'committed',receipt:{outcome:'purchase',rewards:[{name:'Test tank',quantity:1}]}};},...overrides}};
 return {ui,value,calls,quote};
}
test('one purchase click prepares then applies Okarun and ordinary items with selected payment/quantity',async()=>{
 for(const id of [99000901,12345]){const f=fixture();f.value.goods.goodsId=id;f.quote.goods_id=id;f.value.quantity=3;f.quote.quantity=3;f.quote.total_price=3000;
 await run(f.ui,f.value,'buy');assert.deepEqual(f.calls.map(c=>c[0]),['prepare','apply']);assert.equal(f.calls[0][1].quantity,3);assert.equal(f.value.stage,'done');assert.equal(f.value.busy,false);}
});
test('changed authoritative price requires explicit confirmation before charge',async()=>{
 const f=fixture();f.quote.unit_price=1200;f.quote.total_price=1200;await run(f.ui,f.value,'buy');
 assert.deepEqual(f.calls.map(c=>c[0]),['prepare']);assert.equal(f.value.stage,'confirm');assert.match(f.value.notice,/thay đổi/);
 await run(f.ui,f.value,'apply');assert.equal(f.calls.at(-1)[0],'apply');
});
test('duplicate clicks do not purchase twice',async()=>{
 let resolve;const f=fixture({prepareShop:()=>new Promise(r=>resolve=r)});
 const first=run(f.ui,f.value,'buy');await run(f.ui,f.value,'buy');resolve({quote:f.quote});await first;
 assert.equal(f.calls.filter(c=>c[0]==='apply').length,1);assert.match(f.value.notice,/Đã mua/);
});
test('session switch cancels pending preparation',async()=>{
 let resolve;const f=fixture({prepareShop:()=>new Promise(r=>resolve=r)});
 const first=run(f.ui,f.value,'buy');await run(f.ui,f.value,'buy');assert.equal(f.value.busy,true);
 f.ui.client.generation++;resolve({quote:f.quote});await first;assert.equal(f.calls.length,0);
});
test('insufficient funds never applies and leaves a visible error',async()=>{
 const f=fixture({prepareShop:async()=>{throw Error('Không đủ Bạc');}});await run(f.ui,f.value,'buy');
 assert.equal(f.calls.length,0);assert.equal(f.value.notice,'Không đủ Bạc');assert.equal(f.value.busy,false);
});
test('invalid quantity never requests purchase',async()=>{const f=fixture();f.value.quantity=0;await run(f.ui,f.value,'buy');assert.equal(f.calls.length,0);});
test('ambiguous apply keeps reconciliation state and blocks another purchase',async()=>{
 const f=fixture({applyShop:async()=>{f.ui.snapshot.normalShop={pending:{operationId:'test'}};throw Error('Kiểm tra kết quả');}});
 await run(f.ui,f.value,'buy');await run(f.ui,f.value,'buy');assert.equal(f.calls.length,1);assert.match(f.value.notice,/Kiểm tra/);
});
test('tab switching keeps same music and playback position; effects, mute and lifecycle respected',async()=>{
 const old={document:globalThis.document,fetch:globalThis.fetch,Audio:globalThis.Audio};
 const events=new Map(),voices=[];
 globalThis.document={hidden:false,addEventListener:(n,f)=>events.set(n,f),removeEventListener:n=>events.delete(n)};
 globalThis.fetch=async()=>({ok:true,json:async()=>({screens:{boot:'background'},assets:{background:{url:'test-music'},common:{url:'test-effect'}}})});
 globalThis.Audio=class{constructor(url){this.url=url;this.paused=true;this.currentTime=0;this.plays=0;voices.push(this);}pause(){this.paused=true;}async play(){this.plays++;this.paused=false;}load(){}removeAttribute(){}addEventListener(){}};
 try{const audio=new M82MenuAudio({storage:{getItem:()=>null,setItem(){}}});await audio.ready;
 assert.equal(audio.music.paused,true);audio.onGesture();await Promise.resolve();const music=audio.music;music.currentTime=42;
 audio.effect();await Promise.resolve();assert.equal(audio.voices.size,1);
 document.hidden=true;events.get('visibilitychange')();await Promise.resolve();
 assert.equal(audio.music,music);assert.equal(music.paused,false);assert.equal(music.currentTime,42);assert.equal(audio.voices.size,0);
 audio.effect();assert.equal(audio.voices.size,0);document.hidden=false;events.get('visibilitychange')();assert.equal(music.plays,1);
 audio.setPreferences({musicOn:false});assert.equal(music.paused,true);audio.setPreferences({musicOn:true});await Promise.resolve();
 audio.setActive(false);assert.equal(music.paused,true);audio.setActive(true);await Promise.resolve();audio.dispose();assert.equal(music.paused,true);assert.equal(events.size,0);
 }finally{Object.assign(globalThis,old);}
});
