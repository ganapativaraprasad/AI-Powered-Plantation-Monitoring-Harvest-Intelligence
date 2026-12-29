export type Area = { _id: string; name: string; region: string; farm: string; sections: string[];
  supervisor_id: string; supervisor_name: string; source: string; flight_plan?: { altitude_m: number; duration_min: number; image_type: string } }
export type EditEvent = {at:string;user_name:string;fields:string[]}
export type ImageRecord = { _id: string; name: string; view: 'top' | 'close'; captured_on?: string; bytes: number }
export type AnalysisMode = 'tree'|'fruit'|'both'
export type ReportKind = 'tree'|'health'|'harvest'
export type ReportStatus = 'saved'|'submitted'|'approved'|'rejected'|'recheck'
export type AnalysisReport = {
  status:ReportStatus; saved_at:string; saved_by:string; notes:string; manager_notes?:string; observed_on?:string;
  images_count?:number; images_uploaded?:number; total_count?:number; proposed_date?:string; candidate_ids?:string[];
  items?:{result_id:string;images:string[];count?:number;species?:Record<string,number>;verified_oil_palm?:number;tree_provider?:TreeProvider;
    findings?:{condition?:string;validated_maturity?:string;harvest_disposition?:string}[]}[];
}
export type Survey = { _id: string; area_id: string; area_name: string; section: string; survey_date: string; state: string;
  source: string; farmer_id?: string; farmer_name?: string; farm_id?: string; farm_name?: string; section_id?: string; created_by?: string; author_role?: string; manager_id?: string; field_observations?: string; supervisor_notes?: string; supervisor_id: string; supervisor_name: string; images: ImageRecord[]; notes: string; manager_notes?: string;
  review: { notes?: string; candidate_ids?: string[]; proposed_date?: string };
  analysis_mode?:AnalysisMode; reports?:Partial<Record<ReportKind,AnalysisReport>>;
  revision:number;
  plan?: { approved_date: string; progress: string; actual_date?: string; quantity?: number; unit?: string }; history: { action: string; notes?: string; user: string; at: string; previous_date?:string;new_date?:string }[] }
export type Timing = { status?: string; broad_horizon?: string; estimated_days_min?: number | null; estimated_days_max?: number; harvest_window_start?: string;
  harvest_window_end?: string; suggested_harvest_date?: string; recommended_reinspection_date?: string; harvest_estimation_limitations?: string[]; conditional_on_attachment?: boolean }
export type FruitRecord = { subject_status?: string; seconds?: number; filename?: string; serving_model?: string; prompt_version?: string; analysis_mode?: string; customization_method?: string; options?: {model?: string};
  validated_maturity?: string; validated_harvest_status?: string; harvest_disposition?: string; validated_detachment?: string; validated_kernel_health?: string;
  validated_cavity_summary?: string; requires_review?: boolean; flags?: string[]; error?: string;
  requests?: {stage?: string; error?: string; seconds?: number; input_tokens?: number | null; output_tokens?: number | null; total_tokens?: number | null}[];
  individual_bunches?: FruitRecord[]; source_region?: {source_pixels?: number[]}; fruit_intelligence?: {fruit_condition?: string; attention_required?: boolean; attention_category?: string[]; harvest_time?: Timing};
  verification?: {maturity_stage?: string}; assessment?: {maturity_stage?: string; fruit_colour?: string; fruit_surface_condition?: string; subject_type?: string; fruit_visibility?: string; maturity_assessment_limitations?: string[]; harvest_readiness_limitations?: string[]; internal_seed_visibility?: string; fruit_identification?: string; development_stage?: string; visible_fruit_health?: string; disease_symptoms?: string; suspected_disease?: string;
    pest_damage?: string; physical_damage?: string; severity?: string; ripening_condition?: string; detailed_observations?: string[];
    recommendations?: string[]; recommended_harvest_action?: string} }
export type TreeProvider = 'gemini'|'local'|'mock'
export const treeProviderNames: Record<TreeProvider,string> = {gemini:'Gemini', local:'Local palm model', mock:'Demo counts'}
type PalmMarker = {marker_id:number;review_reason?:string}
export type Result = { _id: string; kind: 'fruit'|'tree'; source: string; image_ids: string[]; analysis_status: string; error?: string; created_at?: string; tree_provider?:TreeProvider;
  record?: FruitRecord & { is_mock?: boolean; serving_models?: string[]; model_version?: string; total_tree_count?: number; annotated_image_url?: string;
    tree_counts_by_type?: Record<string,number>; partial_tree_count?: number; uncertain_detection_count?: number;
    trees?:PalmMarker[];review_proposals?:PalmMarker[] } }
export type Candidate = {id: string; result_id: string; label: string; maturity: string; readiness: string; source: string}
export type Job = { _id: string; kind: string; status: string; total: number; done: number; failed: number; active: boolean; tree_stage?: string; tree_fraction?: number; tree_retry?: {delay: number; attempt: number; attempts: number} | null; fruit_stage?: string; fruit_model?: string; fruit_started_at?: string; created_at?: string;
  phase?:'tree'|'fruit'|'both'; tree_status?:string; fruit_status?:string; tree_provider?:TreeProvider;cancel_requested?:boolean;requested_by?:string }
export type SurveyDetail = {survey: Survey; results: Result[]; candidates: Candidate[]; job?: Job }
export type Notice = { _id: string; survey_id: string; message: string; subject?:string; status?:string; report_kind?:ReportKind; read: boolean; created_at: string }
