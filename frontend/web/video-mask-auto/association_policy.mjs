export const WEAK_BOOK_SUPPORT=Object.freeze({scoreThreshold:.08,strongScoreThreshold:.10,minPixels:512,minFraction:.10});
export const WEAK_OBJECT_SUPPORT=Object.freeze({scoreThreshold:.05,minPixels:512,minFraction:.50});
export const STRONG_BOOK_SUPPORT=Object.freeze({classId:84,scoreThreshold:.10,maxAreaFraction:.90});
export const STRONG_OBJECT_SUPPORT=Object.freeze({scoreThreshold:.50,maxAreaFraction:.90});
export const OBJECT_CONTINUITY=Object.freeze({classIds:Object.freeze([44,47,77,84,88]),maxGapMs:250,maxChainMs:2000,
  minPixels:512,minFraction:.5,minMemoryFraction:.5,maxAreaRatio:2,minMemoryPixels:10000,maxPlanes:3});

export function checkedOptions({width=1280,height=720,maxObjects=3,
  proximityRadius=Math.ceil(Math.min(width,height)*.025),minContactFraction=.01,
  maxObjectAreaFraction=.45,minObjectPixels=16,heldClassIds=[44,47,77,84,88]}={}) {
  for(const v of [width,height]) if(!Number.isSafeInteger(v)||v<1)throw RangeError('Invalid image shape');
  if(width*height>921600)throw RangeError('Image exceeds diagnostic size limit');
  for(const v of [maxObjects,proximityRadius])if(!Number.isSafeInteger(v)||v<0)throw RangeError('Invalid selection limit');
  if(!Number.isSafeInteger(minObjectPixels)||minObjectPixels<1)throw RangeError('Invalid minimum area');
  for(const v of [minContactFraction,maxObjectAreaFraction])if(!Number.isFinite(v)||v<0||v>1)throw RangeError('Invalid proportion');
  return {width,height,maxObjects,proximityRadius,minContactFraction,maxObjectAreaFraction,minObjectPixels,heldClassIds:[...heldClassIds]};
}

export function metadata(detections, options={}) {
  const opts=checkedOptions(options),queries=[],slots=new Map();
  if(!Array.isArray(detections)||detections.length>100)throw RangeError('Invalid detections');
  const candidates=detections.map((d,order)=>{
    if(!Number.isSafeInteger(d.queryIndex)||d.queryIndex<0||d.queryIndex>=100||
       !Number.isSafeInteger(d.classId)||d.classId<0||d.classId>=91||
       !Number.isFinite(d.score)||d.score<0||d.score>1||
       d.width!==opts.width||d.height!==opts.height)throw RangeError('Invalid detection metadata');
    if(d.weak!==undefined&&typeof d.weak!=='boolean')throw RangeError('Invalid weak detection flag');
    if(d.weak&&d.classId!==1)throw RangeError('Only a person can be a weak candidate');
    if(!slots.has(d.queryIndex)){slots.set(d.queryIndex,queries.length);queries.push(d.queryIndex);}
    return {...d,weak:!!d.weak,order,slot:slots.get(d.queryIndex)};
  });
  const people=new Set(candidates.filter(x=>x.classId===1&&!x.weak).map(x=>x.slot));
  const weakPeople=candidates.filter(x=>x.classId===1&&x.weak);
  for(const w of weakPeople)if(people.has(w.slot))throw RangeError('A query cannot be both a strong and a weak person detection');
  const objects=[...new Set(candidates.filter(x=>x.classId!==1&&opts.heldClassIds.includes(x.classId)).map(x=>x.slot))];
  const pairs=[];for(let i=0;i<objects.length;i++)for(let j=0;j<i;j++)pairs.push([objects[j],objects[i]]);
  return {options:opts,candidates,queries,people,weakPeople,objects,pairs};
}

export function selectFromStatistics(meta,stats) {
  const o=meta.options,size=o.width*o.height,n=meta.queries.length;
  for(const key of ['area','added','contact','personOverlap','intersections'])if(!Array.isArray(stats?.[key]))throw RangeError('Missing statistics');
  if(stats.area.length!==n||stats.added.length!==n||stats.contact.length!==n||stats.personOverlap.length!==n||stats.intersections.length!==meta.pairs.length)throw RangeError('Invalid statistics shape');
  for(let i=0;i<n;i++)for(const key of ['area','added','contact','personOverlap']){
    const v=stats[key][i];if(!Number.isSafeInteger(v)||v<0||v>size||(key!=='area'&&v>stats.area[i]))throw RangeError('Invalid statistics value');
  }
  const continuity=Array.isArray(stats.memoryOverlap);
  if(continuity){
    const M=stats.memoryOverlap.length;
    if(M>OBJECT_CONTINUITY.maxPlanes||!Array.isArray(stats.memoryAreas)||stats.memoryAreas.length!==M)throw RangeError('Invalid memory statistics');
    for(let k=0;k<M;k++){
      const ov=stats.memoryOverlap[k],a=stats.memoryAreas[k];
      if(!Array.isArray(ov)||ov.length!==n||!Number.isSafeInteger(a)||a<=0||a>size)throw RangeError('Invalid memory statistics');
      for(let i=0;i<n;i++){const v=ov[i];if(!Number.isSafeInteger(v)||v<0||v>stats.area[i]||v>a)throw RangeError('Invalid memory overlap');}
    }
  }
  const continuedIndex=d=>{
    if(!continuity||!OBJECT_CONTINUITY.classIds.includes(d.classId))return -1;
    let best=-1,bestOverlap=0;
    for(let k=0;k<stats.memoryOverlap.length;k++){
      const ov=stats.memoryOverlap[k][d.slot],a=stats.memoryAreas[k];
      if(ov>=OBJECT_CONTINUITY.minPixels&&ov/d.area>=OBJECT_CONTINUITY.minFraction&&ov/a>=OBJECT_CONTINUITY.minMemoryFraction&&
         d.area<=a*OBJECT_CONTINUITY.maxAreaRatio&&ov>bestOverlap){best=k;bestOverlap=ov;}
    }
    return best;
  };
  const intersections=new Map();meta.pairs.forEach(([a,b],i)=>{
    const v=stats.intersections[i];if(!Number.isSafeInteger(v)||v<0||v>Math.min(stats.area[a],stats.area[b]))throw RangeError('Intersection');
    intersections.set([Math.min(a,b),Math.max(a,b)].join(','),v);
  });
  const candidates=meta.candidates.map(d=>({...d,area:stats.area[d.slot]}));
  const people=candidates.filter(d=>d.classId===1&&!d.weak&&d.area>0);
  people.sort((a,b)=>b.area-a.area||b.score-a.score||a.queryIndex-b.queryIndex);
  if(!people.length)return [];
  const selected=[],personQueries=new Set();
  for(const person of people){if(personQueries.has(person.queryIndex))continue;personQueries.add(person.queryIndex);selected.push({...person,role:'person',association:'all-current-person-masks'});}
  const selectedObjects=[],allowed=new Set(o.heldClassIds);
  const objects=candidates.filter(d=>allowed.has(d.classId)&&d.classId!==1);
  objects.sort((a,b)=>b.score-a.score||a.queryIndex-b.queryIndex||a.classId-b.classId);
  for(const object of objects){
    if(selectedObjects.length>=o.maxObjects)break;
    const maxAreaFraction=(object.classId===STRONG_BOOK_SUPPORT.classId&&object.score>STRONG_BOOK_SUPPORT.scoreThreshold)?STRONG_BOOK_SUPPORT.maxAreaFraction:
      object.score>STRONG_OBJECT_SUPPORT.scoreThreshold?STRONG_OBJECT_SUPPORT.maxAreaFraction:o.maxObjectAreaFraction;
    if(object.area<o.minObjectPixels||object.area>size*maxAreaFraction)continue;
    let normal=object.score>WEAK_BOOK_SUPPORT.strongScoreThreshold;
    if(!normal){
      const overlap=stats.personOverlap[object.slot];
      const oldWeakBook=object.classId===84&&object.score>WEAK_BOOK_SUPPORT.scoreThreshold&&overlap>=WEAK_BOOK_SUPPORT.minPixels&&overlap/object.area>=WEAK_BOOK_SUPPORT.minFraction;
      const newWeakObject=object.score>WEAK_OBJECT_SUPPORT.scoreThreshold&&overlap>=WEAK_OBJECT_SUPPORT.minPixels&&overlap/object.area>=WEAK_OBJECT_SUPPORT.minFraction;
      normal=oldWeakBook||newWeakObject;
    }
    if(selected.some(d=>d.queryIndex===object.queryIndex))continue;
    const contactPixels=stats.contact[object.slot],contactOk=contactPixels>=Math.max(1,Math.ceil(object.area*o.minContactFraction));
    let association='current-person-proximity',memoryIndex=null;
    if(!(normal&&contactOk)){
      const k=continuedIndex(object);if(k<0)continue;
      association='object-continuity';memoryIndex=k;
    }
    if(selectedObjects.some(d=>{
      const intersection=intersections.get([Math.min(d.slot,object.slot),Math.max(d.slot,object.slot)].join(','));
      if(intersection===undefined)throw RangeError('Missing intersection');
      const union=d.area+object.area-intersection,iou=union===0?0:intersection/union;
      if(iou>=.95)return true;if(object.area<=d.area||iou<.5)return false;
      return intersection>=d.area*.95;
    }))continue;
    const item={...object,role:'object',association,contactPixels,memoryIndex};selectedObjects.push(item);selected.push(item);
  }
  return selected;
}

export function statisticsReference(detections,current,options={},memories=[]) {
  const meta=metadata(detections,options),{width:w,height:h,proximityRadius:r}=meta.options,size=w*h;
  const masks=meta.queries.map(q=>detections.find(x=>x.queryIndex===q).mask);
  for(const d of detections){if(!(d.mask instanceof Uint8Array)||d.mask.length!==size)throw RangeError('Invalid mask shape');for(const x of d.mask)if(x!==0&&x!==1)throw RangeError('Invalid mask value');const first=masks[meta.queries.indexOf(d.queryIndex)];if(d.mask.some((x,i)=>x!==first[i]))throw RangeError('Conflicting masks for one query');}
  if(current!==undefined){if(!(current instanceof Uint8Array)||current.length!==size)throw RangeError('Invalid current mask shape');for(const x of current)if(x!==0&&x!==1)throw RangeError('Invalid current mask value');}
  if(!Array.isArray(memories)||memories.length>OBJECT_CONTINUITY.maxPlanes)throw RangeError('Invalid memory plane');
  for(const m of memories){if(!(m.plane instanceof Uint8Array)||m.plane.length!==size)throw RangeError('Invalid memory plane shape');for(const x of m.plane)if(x!==0&&x!==1)throw RangeError('Invalid memory plane value');}
  const person=new Uint8Array(size),near=new Uint8Array(size);
  for(const slot of meta.people)for(let i=0;i<size;i++)person[i]|=masks[slot][i];
  for(let y=0;y<h;y++)for(let x=0;x<w;x++)if(person[y*w+x])for(let yy=Math.max(0,y-r);yy<=Math.min(h-1,y+r);yy++)for(let xx=Math.max(0,x-r);xx<=Math.min(w-1,x+r);xx++)near[yy*w+xx]=1;
  const stats={area:[],added:[],contact:[],personOverlap:[],intersections:[],personArea:0};
  for(const mask of masks){let a=0,n=0,c=0,overlap=0;for(let i=0;i<size;i++){a+=mask[i];n+=mask[i]&&!(current?.[i])?1:0;c+=mask[i]&near[i];overlap+=mask[i]&person[i];}stats.area.push(a);stats.added.push(n);stats.contact.push(c);stats.personOverlap.push(overlap);}
  for(const[a,b]of meta.pairs){let sum=0;for(let i=0;i<size;i++)sum+=masks[a][i]&masks[b][i];stats.intersections.push(sum);}
  for(let i=0;i<size;i++)stats.personArea+=person[i];
  if(memories.length){
    stats.memoryOverlap=memories.map(m=>masks.map(mask=>{let sum=0;for(let i=0;i<size;i++)sum+=mask[i]&m.plane[i];return sum;}));
    stats.memoryAreas=memories.map(m=>{let a=0;for(let i=0;i<size;i++)a+=m.plane[i];return a;});
    stats.memoryClasses=memories.map(m=>m.classId);
  }
  return {meta,stats,masks,person,near};
}
