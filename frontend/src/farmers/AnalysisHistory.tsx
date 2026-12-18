import { useState } from 'react'
import { Link } from 'react-router-dom'
import { isTelugu, t } from '../language'
import { Badge, label, Panel, Pending, useData } from '../shared'
import type { Result } from '../types'
import { FilterBar, FilterInput, fmt, Pager, Table, useTable, ValueHelp, type Page, type Selected } from './tables'

type AnalysisRow = Pick<Result, '_id'|'kind'|'analysis_status'|'created_at'|'record'> & {
  source?: string
  survey_id: string
  farm_id: string
  farm_name?: string
  section?: string
  image_count: number
}

const kinds:[string,string][]=[['tree','Tree counting'],['fruit','Fruit and harvest']]
const statuses:[string,string][]=[['completed','Completed'],['failed','Failed']]
const resultPath=(row:AnalysisRow)=>'/surveys/'+encodeURIComponent(row.survey_id)+'/results?'+
  new URLSearchParams({view:row.kind,result:row._id})

export function AnalysisHistory({farmerId}:{farmerId:string}) {
  const controls=useTable('/farmers/'+encodeURIComponent(farmerId)+'/analysis-history',{},'created_at')
  const [selectedFarm,setSelectedFarm]=useState<Selected|null>(null)
  const {data,error,reload}=useData<Page<AnalysisRow>&{timezone:string}>(controls.url)
  const {draft,setDraft}=controls
  const dateFormat=data&&new Intl.DateTimeFormat(isTelugu()?'te-IN':'en-IN',{
    dateStyle:'medium',timeStyle:'short',timeZone:data.timezone,
  })
  return <>
    <FilterBar controls={controls} openByDefault>
      <FilterInput label="Survey or result ID" name="q" values={draft} change={setDraft}/>
      <ValueHelp label="Farm" kind="farm" context={{farmer_id:farmerId}}
        value={draft.farm_id?(selectedFarm?._id===draft.farm_id?selectedFarm:{_id:draft.farm_id}):null}
        onChange={farm=>{setSelectedFarm(farm);setDraft({...draft,farm_id:farm?._id||''})}}/>
      <FilterInput label="Analysis Type" name="kind" values={draft} change={setDraft} options={kinds}/>
      <FilterInput label="Analysis Status" name="analysis_status" values={draft} change={setDraft} options={statuses}/>
      <FilterInput label="Analysis date from" name="analysis_from" values={draft} change={setDraft} type="date"/>
      <FilterInput label="Analysis date to" name="analysis_to" values={draft} change={setDraft} type="date"/>
    </FilterBar>
    <Panel title="AI Analysis History" sub={data?.timezone}>
      {error||!data?<Pending error={error} retry={reload}/>:<>
        <Table items={data.items} sort={controls.sort} direction={controls.direction} onSort={controls.order} rowTo={resultPath} columns={[
          {label:'Analysis Date',key:'created_at',value:row=>row.created_at?dateFormat?.format(new Date(row.created_at)):'—'},
          {label:'Farm Name',key:'farm_name',value:row=>row.farm_name||row.farm_id},
          {label:'Section',value:row=>row.section||'—'},
          {label:'Survey ID',key:'survey_id',value:row=>row.survey_id},
          {label:'Analysis Type',key:'kind',value:row=>t(row.kind==='tree'?'Tree counting':'Fruit and harvest')},
          {label:'Analysis Status',key:'analysis_status',value:row=><Badge value={row.analysis_status}/>},
          {label:'Source',value:row=>row.source==='seeded'?t('Demo record'):
            row.source==='mock'||row.record?.is_mock?t('Demo result'):
              row.source==='gemini'||row.source==='provider'?'Gemini':row.source||'—'},
          {label:'Images',numeric:true,value:row=>fmt(row.image_count)},
          {label:'Result',value:row=>row.kind==='tree'?fmt(row.record?.total_tree_count):
            row.record?.validated_maturity?label(row.record.validated_maturity):'—'},
          {label:'Actions',value:row=><Link className="table-link" to={resultPath(row)}>{t('View Result')}</Link>},
        ]}/>
        <Pager total={data.total} offset={controls.offset} limit={controls.limit} change={controls.turn}/>
      </>}
    </Panel>
  </>
}
