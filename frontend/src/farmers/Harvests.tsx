import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type User } from '../api'
import { t } from '../language'
import { useConfirm } from '../popups'
import { Badge, Panel, Pending, RecordDialog, prettyDate, today, useData } from '../shared'
import { Field, FormActions, useDirtyForm } from './Directory'
import { Facts, FilterBar, FilterInput, fmt, Indicators, Pager, Table, useTable, ValueHelp, type Harvest, type HarvestPage, type Selected } from './tables'

const statuses:[string,string][]=[['not_started','Not started'],['in_progress','In progress'],['completed','Completed']]

function HarvestRecordForm({farmId,record,close}:{farmId:string;record?:Harvest;close:()=>void}) {
  const form=useDirtyForm()
  const confirm=useConfirm()
  const [section,setSection]=useState<Selected|null>(record?.section_id?{_id:record.section_id,name:record.section}:null)
  async function save(fields:FormData) {
    const path='/farms/'+farmId+'/harvests'
    const data={...Object.fromEntries(fields),section_id:section?._id||null,quantity:Number(fields.get('quantity'))}
    if(record)await api.put(path+'/'+record._id,data)
    else await api.post(path,data)
    close()
  }
  return <Panel title={record?'Correct Historical Harvest':'Record Historical Harvest'}>
    <form className="form registry-form" onChange={form.changed} onSubmit={e=>void form.submit(e,save)}>
      <div className="filter-grid">
        <ValueHelp label="Section" kind="section" value={section} onChange={row=>{form.changed();setSection(row)}} context={{farm_id:farmId}}/>
        <Field label="Actual Harvest Date" name="actual_date" type="date" required max={today()} defaultValue={record?.actual_date}/>
        <Field label="Harvest Quantity" name="quantity" type="number" required min="0.001" step="any" defaultValue={record?.quantity?.toString()}/>
        <Field label="Unit" name="unit" options={ [['kg','kg'],['tonnes','tonnes']] } defaultValue={record?.unit}/>
        <Field label="Event Reference" name="event_reference" required maxLength={100} defaultValue={record?.event_reference}/>
        <Field label="Historical record note" name="notes" required type="textarea" maxLength={3000} defaultValue={record?.notes}/>
      </div>
      <FormActions form={form} back={'/farms/'+farmId+'/harvests'}/>
      <button type="button" className="text-button" onClick={async()=>{if(!form.dirty||await confirm(t('Discard unsaved changes?')))close()}}>{t('Close form')}</button>
    </form>
  </Panel>
}

export function Harvests({farmerId,farmId,user,onChanged}:{farmerId:string;farmId?:string;user:User;onChanged?:()=>void}) {
  const controls=useTable('/farmers/'+farmerId+'/harvests',farmId?{farm_id:farmId}:{},'actual_date')
  const {data,error,reload}=useData<HarvestPage>(controls.url)
  const {draft,setDraft}=controls
  const [selection,select]=useState<Harvest>()
  const [editing,edit]=useState<Harvest|true>()
  const scopedFarm=farmId||draft.farm_id||''
  const harvest=useData<Harvest>(selection?'/farms/'+selection.farm_id+'/harvests/'+selection._id:'',0,fetchRecord)
  const summary=data?.summary
  const farmMetrics=farmId?data?.farm_metrics[farmId]:undefined
  const sectionMetrics=draft.section_id?data?.section_metrics[draft.section_id]:undefined
  const metrics=sectionMetrics||farmMetrics
  return <>
    {summary&&<Indicators items={ [['Total Completed Harvests',summary.completed_count],['Total Recorded Harvest Quantity',summary.completed_count?fmt(summary.quantity_kg)+' '+t('kg'):'—'],
      ['Last Actual Harvest Date',prettyDate(summary.last_actual_date)],['Upcoming Approved Harvests',summary.upcoming],['Farms Due for Inspection',summary.due_for_inspection]] }/>}
    {metrics&&<Panel title="Harvest Cycle"><Facts items={ [['Days Since Last Harvest',fmt(metrics.days_since)],['Previous Harvest Date',prettyDate(metrics.previous_actual_date)],['Average Interval (days)',fmt(metrics.average_interval)],['Median Interval (days)',fmt(metrics.median_interval)]] }/></Panel>}
    <FilterBar controls={controls}>
      {!farmId&&<ValueHelp label="Farm" kind="farm" context={{farmer_id:farmerId}} value={draft.farm_id?{_id:draft.farm_id,name:draft.farm_name}:null}
        onChange={row=>setDraft({...draft,farm_id:row?._id||'',farm_name:row?.name||'',section_id:'',section_name:'',harvest_id:'',harvest_name:''})}/>}
      <ValueHelp label="Section" kind="section" context={{farm_id:scopedFarm}} disabled={!scopedFarm}
        value={draft.section_id?{_id:draft.section_id,name:draft.section_name}:null}
        onChange={row=>setDraft({...draft,section_id:row?._id||'',section_name:row?.name||'',harvest_id:'',harvest_name:''})}/>
      <ValueHelp label="Harvest ID" kind="harvest" context={{farm_id:scopedFarm,section_id:draft.section_id||''}} disabled={!scopedFarm}
        value={draft.harvest_id?{_id:draft.harvest_id,name:draft.harvest_name}:null}
        onChange={row=>setDraft({...draft,harvest_id:row?._id||'',harvest_name:row?.name||''})}/>
      <FilterInput label="Harvest Status" name="status" values={draft} change={setDraft} options={statuses}/>
      {([['Actual harvest date from','actual_from'],['Actual harvest date to','actual_to'],['Approved date from','approved_from'],['Approved date to','approved_to']]).map(([label,name])=>
        <FilterInput label={label} name={name} key={name} type="date" values={draft} change={setDraft}/>)}
    </FilterBar>
    {farmId&&user.role==='manager'&&<div className="actions registry-toolbar"><button className="button" onClick={()=>edit(true)}>{t('Record Historical Harvest')}</button></div>}
    {editing&&farmId&&<HarvestRecordForm key={editing===true?'new':editing._id} farmId={farmId} record={editing===true?undefined:editing} close={()=>{edit(undefined);select(undefined);reload();onChanged?.()}}/>}
    <Panel title="Harvest History">{error||!data?<Pending error={error} retry={reload}/>:<>
      <Table items={data.items} onSort={controls.order} sort={controls.sort} direction={controls.direction} onOpenRow={select} columns={[
        {label:'Harvest ID',key:'_id',value:r=><button className="text-button" onClick={()=>select(r)}>{r._id}</button>},
        {label:'Farm',key:'farm_name',value:r=><Link to={'/farms/'+r.farm_id+'/harvests'}>{r.farm_name||r.farm_id}</Link>},
        {label:'Section',key:'section',value:r=>r.section||'—'},
        {label:'Previous Harvest Date',key:'previous_actual_date',value:r=>prettyDate(r.previous_actual_date)},
        {label:'Proposed Harvest Date',key:'proposed_date',value:r=>prettyDate(r.proposed_date)},
        {label:'Approved Harvest Date',key:'approved_date',value:r=>prettyDate(r.approved_date)},
        {label:'Actual Harvest Date',key:'actual_date',value:r=>prettyDate(r.actual_date)},
        {label:'Harvest Interval (days)',key:'interval',numeric:true,value:r=>fmt(r.interval)},
        {label:'Harvest Quantity',key:'quantity',numeric:true,value:r=>fmt(r.quantity)},{label:'Unit',value:r=>r.unit?t(r.unit):'—'},
        {label:'Status',key:'status',value:r=><Badge value={r.status}/>},{label:'Source',value:r=>t(r.source==='workflow'?'Approved workflow':'Historical entry')},
        {label:'Actions',value:r=><button className="text-button" onClick={()=>select(r)}>{t('View Details')}</button>},
      ]}/><Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
    </>}</Panel>
    {selection&&<RecordDialog title="Harvest Details" onClose={()=>select(undefined)}>
      {harvest.error||!harvest.data?<Pending error={harvest.error} retry={harvest.reload}/>:<><Facts items={ [
        ['Harvest ID',harvest.data._id],['Farm',harvest.data.farm_name],['Actual Harvest Date',prettyDate(harvest.data.actual_date)],['Approved Harvest Date',prettyDate(harvest.data.approved_date)],
        ['Status',<Badge value={harvest.data.status}/>],['Harvest Quantity',fmt(harvest.data.quantity)+' '+t(harvest.data.unit||'')],
        ['Event Reference',harvest.data.event_reference],['Historical record note',harvest.data.notes]] }/>
        {harvest.data.survey_id&&<Link to={'/surveys/'+harvest.data.survey_id+(user.role==='manager'?'/decision':'/results')}>{t('View Survey')}</Link>}
        {farmId&&user.role==='manager'&&harvest.data.source==='historical'&&<button className="button secondary"
          onClick={()=>{edit(harvest.data);select(undefined)}}>{t('Correct Historical Harvest')}</button>}</>}
    </RecordDialog>}
  </>
}

async function fetchRecord(path:string,signal:AbortSignal) {
  if(!path)return undefined as unknown as Harvest
  return (await api.get<Harvest>(path,{signal})).data
}
