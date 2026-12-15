import { t } from './language'
import { useState } from 'react'
import { BarChart3, ClipboardCheck, Crosshair, Gauge, ScanSearch, TriangleAlert } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Empty, Header, MetricCards, Panel, Pending, label, useData } from './shared'
import { api, errorMessage, type User } from './api'

type Metrics={verified_count:number; accuracy_across_verified:number|null;macro_precision:number|null;macro_recall:number|null;macro_f1:number|null;abnormal_recall:number|null;coverage:number|null;
  confusion_matrix:{expected:string;predicted:string;count:number}[];
  per_class:{label:string;support:number;precision:number|null;recall:number|null;f1:number|null}[]}
type Group={model:string;prompt:string;profile:string;metrics:Metrics;timing:{count:number;mae_days:number;rmse_days:number}}
const percent=(v:number|null|undefined)=>v==null?t('N/A'):v.toLocaleString('en-IN',{style:'percent',maximumFractionDigits:1})
export function Performance({user}:{user:User}){
  const [field,setField]=useState('research_classification')
  const {data,error,reload}=useData<{groups:Group[];tasks:Record<string,string[]>}>('/fruit/evaluation/metrics?field='+field)
  const [id,setId]=useState(''),[value,setValue]=useState(''),[source,setSource]=useState(''),[notice,setNotice]=useState('')
  const [dateLabel,setDateLabel]=useState(false)
  return <><Header title={t("Model Performance")} intro={t("Evaluate Gemini against independently verified field labels.")}/>
    {!data||error?<Pending error={error} retry={reload}/>:<>
      <div className="filters"><label>{t("Evaluation task")}<select value={field} onChange={e=>{setValue('');setField(e.target.value)}}>{Object.keys(data.tasks).map(key=><option key={key} value={key}>{label(key)}</option>)}</select></label></div>
      {data.groups.length?<Panel title={t("Model comparison")}><div className="table-wrap"><table><thead><tr><th>{t("Model")}</th><th>{t("Prompt")}</th><th>{t("Accuracy")}</th><th>{t("Precision")}</th><th>{t("Recall")}</th><th>F1</th><th>{t("Abnormal recall")}</th><th>{t("Samples")}</th></tr></thead><tbody>
        {data.groups.map(g=><tr key={g.model+g.prompt+g.profile}><td>{g.model}<small>{g.profile}</small></td><td>{g.prompt}</td><td>{percent(g.metrics.accuracy_across_verified)}</td><td>{percent(g.metrics.macro_precision)}</td><td>{percent(g.metrics.macro_recall)}</td><td>{percent(g.metrics.macro_f1)}</td><td>{percent(g.metrics.abnormal_recall)}</td><td>{g.metrics.verified_count}</td></tr>)}</tbody></table></div></Panel>:
        <Panel title={t("Evaluation Summary")}><MetricCards items={[
          {icon:Gauge,name:'Accuracy',value:'Not evaluated'},
          {icon:Crosshair,name:'Precision',value:'Not evaluated'},
          {icon:ScanSearch,name:'Recall',value:'Not evaluated'},
          {icon:BarChart3,name:'F1-score',value:'Not evaluated'},
          {icon:TriangleAlert,name:'Abnormal fruit recall',value:'Not evaluated',tone:'amber'},
          {icon:ClipboardCheck,name:'Verified samples',value:0,tone:'green'},
        ]}/><Empty>{t("No independent labels are available for your portfolio.")}</Empty></Panel>}
      {data.groups.map(g=><Panel key={g.model+g.prompt+g.profile} title={g.model+' evidence'} sub={t('Coverage ')+percent(g.metrics.coverage)}>
        {g.metrics.per_class.length>0&&<div className="chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={g.metrics.per_class}><CartesianGrid strokeDasharray="3 3"/><XAxis tickFormatter={label} dataKey="label"/><YAxis domain={[0,1]}/><Tooltip/><Bar name={t("Recall")} dataKey="recall" fill="#1267b8"/></BarChart></ResponsiveContainer></div>}
        <h3>{t("Confusion matrix")}</h3>{g.metrics.confusion_matrix.length?<div className="table-wrap"><table><thead><tr><th>{t("Verified label")}</th><th>{t("Prediction")}</th><th>{t("Count")}</th></tr></thead><tbody>{g.metrics.confusion_matrix.map(r=><tr key={r.expected+r.predicted}><td>{label(r.expected)}</td><td>{label(r.predicted)}</td><td>{r.count}</td></tr>)}</tbody></table></div>:<Empty>{t("No labelled classifications for this task.")}</Empty>}
        <p>{g.timing.count?`Verified timing pairs ${g.timing.count} · MAE ${g.timing.mae_days.toFixed(1)} days · RMSE ${g.timing.rmse_days.toFixed(1)} days`:t('Harvest timing error has not been evaluated.')}</p>
      </Panel>)}
      {user.role==='manager'&&<Panel title={t("Record verified ground truth")}><form className="form two" onSubmit={async e=>{e.preventDefault();try{await api.put('/fruit/evaluation/'+encodeURIComponent(id),{field:dateLabel?'verified_readiness_date':field,label:value,source,independently_verified:true});setNotice(t('Verified evidence saved.'));reload()}catch(err){setNotice(errorMessage(err))}}}>
        <label>{t("Result ID")}<input required value={id} onChange={e=>setId(e.target.value)} placeholder={t("From the result JSON export")}/></label>
        <label className="check"><input type="checkbox" checked={dateLabel} onChange={e=>{setDateLabel(e.target.checked);setValue('')}}/> {t("Record actual readiness date")}</label>
        {dateLabel?<label>{t("Observed readiness date")}<input type="date" required value={value} onChange={e=>setValue(e.target.value)}/></label>:<label>{t("Verified classification")}<select required value={value} onChange={e=>setValue(e.target.value)}><option value="">{t("Select label")}</option>{data.tasks[field]?.map(x=><option key={x} value={x}>{label(x)}</option>)}</select></label>}
        <label>{t("Verification source")}<input required minLength={3} value={source} onChange={e=>setSource(e.target.value)}/></label>
        <label className="check"><input type="checkbox" required/> {t("I verified this independently of Gemini")}</label><button className="button">{t("Save evidence")}</button>
      </form>{notice&&<p className="callout" role="status">{notice}</p>}</Panel>}
    </>}
  </>
}
