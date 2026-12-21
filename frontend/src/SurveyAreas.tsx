import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { Link } from 'react-router-dom'
import { ArrowRight, LocateFixed, MapPin, Search, Upload } from 'lucide-react'
import { api, errorMessage, readTimeout, type User } from './api'
import { t } from './language'
import { Badge, Empty, Header, Panel, Pending, useData } from './shared'
import { Facts, fmt, Pager, useLocalPage, type Farm, type Page } from './farmers/tables'
import PlaceSearch, { type MapPlace } from './PlaceSearch'
import './survey-areas.css'

type Land = Pick<Farm,'_id'|'name'|'farmer_id'|'farmer_name'|'latitude'|'longitude'|'state'|'district'|'mandal'|'village'|'land_area'|'land_unit'|'crop_type'|'status'|'boundary'|'boundary_source'|'boundary_version'>
type Selection = {kind:'land'; id:string} | {kind:'region'; name:string; ids:string[]}
const empty:Land[]=[]
const colors=['#167050','#875526','#4756a3','#0d6b86','#883f70','#606d23']
function ownerColor(id:string) {
  return colors[Array.from(id).reduce((hash,c)=>(hash*31+c.charCodeAt(0))>>>0,0)%colors.length]
}
function outline(land:Land):L.LatLngTuple[][] {
  return land.boundary?.coordinates.map(ring=>ring.map(([lng,lat]):L.LatLngTuple=>[lat,lng]))||[]
}
function position(land:Land):L.LatLng|null {
  const ring=outline(land)[0]
  if(ring?.length)return L.latLngBounds(ring).getCenter()
  return land.latitude!=null&&land.longitude!=null?L.latLng(land.latitude,land.longitude):null
}
function bounds(lands:Land[]) {
  const box=L.latLngBounds([])
  for(const land of lands){
    const ring=outline(land)[0]
    if(ring?.length)ring.forEach(p=>box.extend(p))
    else {const pin=position(land);if(pin)box.extend(pin)}
  }
  return box
}
async function loadLands(path:string,signal:AbortSignal) {
  const rows:Land[]=[]
  let page:Page<Land>
  do {
    page=(await api.get<Page<Land>>(path,{params:{limit:100,offset:rows.length},signal,timeout:readTimeout})).data
    rows.push(...page.items)
  }while(page.items.length&&rows.length<page.total)
  return rows
}
function textNode(value:string) {
  const el=document.createElement('span')
  el.textContent=value
  return el
}

function LandMap({lands,selection,onSelect,language,singleFarm=false}:{
  lands:Land[];selection:Selection|null;onSelect:(value:Selection|null)=>void;language:string;singleFarm?:boolean
}) {
  const container=useRef<HTMLDivElement>(null)
  const instance=useRef<L.Map|null>(null)
  const placeMarker=useRef<L.Marker|null>(null)
  const [zoom,setZoom]=useState(10)
  const [tileError,setTileError]=useState(false)
  const removePlace=useCallback(()=>{
    placeMarker.current?.remove()
    placeMarker.current=null
  },[])
  const fit=useCallback(()=>{
    removePlace()
    const box=bounds(lands)
    if(box.isValid())instance.current?.fitBounds(box,{padding:[35,35],maxZoom:singleFarm?17:12,animate:false})
    else instance.current?.setView([16.75,81.5],9,{animate:false})
  },[lands,removePlace,singleFarm])
  function showPlace(place:MapPlace) {
    const map=instance.current
    if(!map)return
    onSelect(null)
    removePlace()
    if(place.bounds)map.fitBounds(place.bounds,{paddingTopLeft:[35,65],paddingBottomRight:[35,30],maxZoom:17,animate:false})
    else map.setView(place.point,place.zoom,{animate:false})
    const pin=textNode('')
    pin.className='place-pin'
    const label=[place.name,place.address].filter(Boolean).join(', ')
    placeMarker.current=L.marker(place.point,{title:label,alt:label,zIndexOffset:1000,
      icon:L.divIcon({className:'land-marker',html:pin,iconSize:[20,20],iconAnchor:[10,19],popupAnchor:[0,-18]})})
      .bindPopup(textNode(label),{autoPan:true,keepInView:true,maxWidth:Math.min(300,Math.max(100,map.getSize().x-64)),
        maxHeight:Math.max(60,Math.min(map.getSize().y,window.visualViewport?.height??window.innerHeight)-100),
        autoPanPaddingTopLeft:L.point(16,64),autoPanPaddingBottomRight:L.point(16,24)}).addTo(map)
    placeMarker.current.openPopup()
  }
  useEffect(()=>{
    const el=container.current!
    const map=L.map(el,{minZoom:2,maxZoom:19,scrollWheelZoom:false,zoomControl:false})
    instance.current=map
    map.on('popupopen',()=>el.scrollIntoView({block:'nearest',inline:'nearest'}))
    L.control.zoom({position:'topleft',zoomInTitle:t('Zoom in'),zoomOutTitle:t('Zoom out')}).addTo(map)
    L.control.scale({imperial:false,position:'bottomleft'}).addTo(map)
    const tiles=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{
      maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map)
    const reportTiles=()=>setTileError(!el.querySelector('.leaflet-tile-loaded'))
    tiles.on('load',reportTiles)
    map.on('zoomend',()=>setZoom(map.getZoom()))
    const observer=new ResizeObserver(()=>map.invalidateSize())
    observer.observe(el)
    return ()=>{observer.disconnect();removePlace();map.remove();instance.current=null}
  },[removePlace])
  useEffect(()=>{fit()},[fit])
  useEffect(()=>{
    const map=instance.current
    if(!map||!selection)return
    removePlace()
    if(selection.kind==='region'){
      const box=bounds(lands.filter(r=>selection.ids.includes(r._id)))
      if(box.isValid())map.fitBounds(box,{padding:[40,40],maxZoom:16,animate:false})
    }else{
      const land=lands.find(row=>row._id===selection.id)
      if(!land)return
      const box=bounds([land])
      if(box.isValid())map.fitBounds(box,{padding:[44,44],maxZoom:17,animate:false})
    }
  },[lands,selection,removePlace])
  useEffect(()=>{
    const map=instance.current
    if(!map)return
    const layers=L.layerGroup().addTo(map)
    const groups=new Map<string,Land[]>()
    for(const row of lands){
      const point=position(row)
      if(!point)continue
      if(!singleFarm&&zoom<14){
        const key=JSON.stringify(zoom<10?[row.state,row.district]:[row.state,row.district,row.mandal,row.village])
        const group=groups.get(key)||[]
        group.push(row);groups.set(key,group)
        continue
      }
      const selected=selection?.kind==='land'&&selection.id===row._id
      const color=ownerColor(row.farmer_id)
      const choose=()=>onSelect({kind:'land',id:row._id})
      const label=singleFarm?row.name:row.farmer_name+' · '+row.name
      const rings=outline(row)
      if(rings.length){
        const parcel=L.polygon(rings,{color,weight:selected?4:2,fillOpacity:selected ? 0.49 : 0.31})
        if(zoom<17)parcel.bindTooltip(textNode(label),{sticky:true})
        parcel.on('click',choose).addTo(layers)
      }
      const dot=textNode('')
      dot.className='land-pin'+(selected?' selected':'')
      dot.style.backgroundColor=color
      const marker=L.marker(point,{icon:L.divIcon({className:'land-marker',html:dot,iconSize:[18,18]}),title:label,alt:label})
      marker.bindTooltip(textNode(label),{direction:'top',permanent:zoom>=17}).on('click',choose).addTo(layers)
    }
    for(const group of groups.values()){
      const name=zoom<10?group[0].district:group[0].village
      const badge=textNode(String(group.length))
      badge.className='land-group'
      const label=name+' · '+group.length+' '+t('farms')
      L.marker(bounds(group).getCenter(),{icon:L.divIcon({className:'land-marker',html:badge,iconSize:[36,36]}),alt:label,title:label})
        .bindTooltip(textNode(name),{permanent:true,direction:'bottom',offset:[0,10]})
        .on('click',()=>onSelect({kind:'region',name,ids:group.map(r=>r._id)})).addTo(layers)
    }
    return ()=>{layers.remove()}
  },[lands,zoom,selection,onSelect,language,singleFarm])
  return <div className="land-map-frame">
    <div className="land-map" ref={container} role="region" aria-label={t('Land map')}/>
    <button className="map-fit" onClick={fit} title={t('Fit mapped lands')} aria-label={t('Fit mapped lands')}><LocateFixed size={18}/></button>
    {!singleFarm&&<PlaceSearch onSelect={showPlace}/>}
    {tileError&&<span className="tile-notice" role="status">{t('Base map tiles unavailable')}</span>}
  </div>
}

function LandDetails({land,user,reload}:{land:Land;user:User;reload:()=>void}) {
  const [problem,setProblem]=useState(''),[busy,setBusy]=useState(false)
  const fileRef=useRef<HTMLInputElement>(null)
  async function importBoundary(file:File) {
    setBusy(true);setProblem('')
    try{
      if(file.size>1024*1024)throw new Error(t('Choose a GeoJSON file under 1 MB.'))
      let value
      try{value=JSON.parse(await file.text())}catch{throw new Error(t('Choose a GeoJSON Polygon or a single polygon feature.'))}
      if(value?.type==='FeatureCollection'&&value.features?.length===1)value=value.features[0]
      if(value?.type==='Feature')value=value.geometry
      if(value?.type!=='Polygon')throw new Error(t('Choose a GeoJSON Polygon or a single polygon feature.'))
      await api.put('/farms/'+land._id+'/boundary',value,{params:{version:land.boundary_version||0}})
      reload()
    }catch(e){setProblem(errorMessage(e))}finally{setBusy(false)}
  }
  return <Panel title={land.name} sub={[land.village,land.mandal,land.district,land.state].filter(Boolean).join(', ')}>
    <Facts items={[
      ['Farmer',<Link to={'/farmers/'+land.farmer_id}>{land.farmer_name}</Link>],['Farm ID',land._id],
      ['Land Area',fmt(land.land_area)+' '+t(land.land_unit)],['Crop Type',t(land.crop_type)],['Farm Status',<Badge value={land.status}/>],
      ['Map coverage',t(coverage(land))],
    ]}/>
    <div className="actions land-actions">
      <Link className="button secondary" to={'/farms/'+land._id}>{t('Farm Details')} <ArrowRight size={15}/></Link>
      {user.role==='supervisor'&&<>
        <Link className="button" to={'/farms/'+land._id+'/new-survey'}>{t('Create Survey')}</Link>
        <button className="text-button" disabled={busy} onClick={()=>fileRef.current?.click()}><Upload size={15}/> {t('Import GeoJSON boundary')}</button>
        <input ref={fileRef} hidden type="file" accept=".geojson,.json,application/geo+json,application/json" aria-label={t('Import GeoJSON boundary')}
          onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void importBoundary(file)}}/>
      </>}
    </div>
    {problem&&<p role="alert" className="alert">{problem}</p>}
  </Panel>
}
function coverage(row:Land) {
  return row.boundary_source==='demo'?'Illustrative demo boundary':row.boundary?'Parcel boundary':position(row)?'GPS point':'Location missing'
}

export function FarmLandMap({farm}:{farm:Farm}) {
  const lands=useMemo(()=>[farm],[farm])
  const [selection,setSelection]=useState<Selection|null>(null)
  return <Panel title="Land map" sub={fmt(farm.land_area)+' '+t(farm.land_unit)+' · '+t(coverage(farm))}>
    {position(farm)?<LandMap lands={lands} selection={selection} onSelect={setSelection} language={document.documentElement.lang} singleFarm/>
      :<Empty>{t('Location missing')}</Empty>}
  </Panel>
}
export default function SurveyAreas({user}:{user:User}) {
  const {data,error,reload}=useData<Land[]>('/survey-lands',0,loadLands)
  const [query,setQuery]=useState(''),[farmer,setFarmer]=useState(''),[district,setDistrict]=useState(''),[status,setStatus]=useState('')
  const [selection,setSelection]=useState<Selection|null>(null)
  const records=data||empty
  const filtered=useMemo(()=>{
    const term=query.trim().toLocaleLowerCase()
    return records.filter(r=>(!farmer||r.farmer_id===farmer)&&(!district||r.district===district)&&(!status||r.status===status)
      &&[r.name,r._id,r.farmer_name,r.farmer_id,r.state,r.district,r.mandal,r.village].some(s=>s?.toLocaleLowerCase().includes(term)))
  },[records,query,farmer,district,status])
  const owners=[...new Map(records.map(r=>[r.farmer_id,r.farmer_name])).entries()].sort((a,b)=>a[1].localeCompare(b[1]))
  const districts=Array.from(new Set(records.map(r=>r.district))).sort()
  const selected=selection?.kind==='land'?filtered.find(r=>r._id===selection.id):undefined
  const region=selection?.kind==='region'?filtered.filter(r=>selection.ids.includes(r._id)):[]
  const mapped=filtered.filter(r=>position(r)).length
  const landPage=useLocalPage(filtered,JSON.stringify([query,farmer,district,status]))
  const regionPage=useLocalPage(region,selection?.kind==='region'?selection.name:'')
  return <>
    <Header title="Survey Areas" intro="Explore registered farms by location and farmer."/>
    <section className="land-explorer">
      <div className="land-filters" onChange={()=>setSelection(null)}>
        <label>{t('Search lands')}<span className="land-search"><Search size={16}/><input type="search" placeholder={t('Farm, farmer or village')} value={query} onChange={e=>setQuery(e.target.value)}/></span></label>
        <label>{t('Farmer')}<select aria-label={t('Farmer')} value={farmer} onChange={e=>setFarmer(e.target.value)}><option value="">{t('All farmers')}</option>{owners.map(([id,name])=><option value={id} key={id}>{name} · {id}</option>)}</select></label>
        <label>{t('District')}<select aria-label={t('District')} value={district} onChange={e=>setDistrict(e.target.value)}><option value="">{t('All districts')}</option>{districts.map(d=><option key={d}>{d}</option>)}</select></label>
        <label>{t('Farm Status')}<select aria-label={t('Farm Status')} value={status} onChange={e=>setStatus(e.target.value)}><option value="">{t('All statuses')}</option>{['active','inactive'].map(s=><option key={s} value={s}>{t(s==='active'?'Active':'Inactive')}</option>)}</select></label>
        {(query||farmer||district||status)&&<button className="text-button" onClick={()=>{setQuery('');setFarmer('');setDistrict('');setStatus('');setSelection(null)}}>{t('Clear')}</button>}
      </div>
      {!data||error?<Pending error={error} retry={reload}/>:<>
        <div className="land-layout"><LandMap lands={filtered} selection={selection} onSelect={setSelection} language={document.documentElement.lang}/>
          <aside className="land-list"><h2>{t('Registered lands')} <span>{filtered.length}</span></h2>
            <div className="land-list-scroll">{landPage.items.map(r=><button key={r._id} aria-pressed={selected?._id===r._id} onClick={()=>setSelection({kind:'land',id:r._id})}>
              <i style={{background:position(r)?ownerColor(r.farmer_id):'#94a3b8'}}/><span><strong>{r.name}</strong><small>{r.farmer_name} · {r.village}</small>
              {(!position(r)||r.boundary_source==='demo')&&<small>{t(coverage(r))}</small>}</span></button>)}
              {!filtered.length&&<p>{t('No matching records.')}</p>}</div>
            {landPage.pager.total>10&&<Pager {...landPage.pager} sizes={false}/>}
          </aside></div>
        <div className="land-caption"><MapPin size={15}/> <span>{mapped} / {filtered.length} {t('lands mapped')}</span>
          {filtered.some(r=>r.boundary_source==='demo')&&<span> · {t('Includes illustrative demo boundaries')}</span>}</div>
      </>}
    </section>
    {selected?<LandDetails key={selected._id} land={selected} user={user} reload={reload}/>:region.length&&selection?.kind==='region'?
      <Panel title={selection.name} sub={t('Select a farm to see land details.')}><div className="land-region-list">{regionPage.items.map(r=><button className="button secondary" key={r._id} onClick={()=>setSelection({kind:'land',id:r._id})}>{r.farmer_name} · {r.name}</button>)}</div>{regionPage.pager.total>10&&<Pager {...regionPage.pager}/>}</Panel>:
      <Panel title="Land details"><p>{t('Select a region or farm on the map, or choose a farm from the list.')}</p></Panel>}
  </>
}
