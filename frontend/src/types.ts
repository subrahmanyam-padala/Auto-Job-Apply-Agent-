export interface User { id: string; email: string }
export interface Preferences { preferred_roles: string[]; preferred_locations: string[]; remote_only: boolean; work_authorization: string | null; availability: string | null }
export interface Skill { id: string; name: string; verification_status: string }
export interface FactRecord { id: string; is_verified: boolean; [name: string]: string | boolean | number | string[] | null }
export interface Profile {
  full_name: string | null; phone: string | null; location: string | null; summary: string | null
  graduation_year: number | null; skills: Skill[]; job_preferences: Preferences | null
  educations: FactRecord[]; experiences: FactRecord[]; projects: FactRecord[]; certifications: FactRecord[]
  evidences: {claim_type: string; claim_text: string; source_type: string}[]
}
export interface Resume { id: string; title: string; original_filename: string; versions: {id: string; version_number: number; is_active: boolean; created_at: string}[] }
export type Eligibility = 'eligible' | 'uncertain' | 'ineligible'
export interface Check { criterion: string; status: 'met' | 'unmet' | 'unknown'; requirement: string; candidate_evidence: string[]; evidence_ids: string[] }
export interface Match {
  eligibility: Eligibility; checks: Check[]; relevance: number | null; semantic_similarity: number | null
  matched_required_skills: string[]; matched_preferred_skills: string[]; missing_mandatory_skills: string[]
  unconfirmed_mandatory_skills: string[]; missing_preferred_skills: string[]
}
export interface Requirements {
  required_skills: string[]; preferred_skills: string[]; review_required: boolean; fields_of_study?: string[]
  minimum_degree?: string | null; minimum_experience_years?: number | null; work_authorization?: string | null
  graduation_year_min?: number | null; graduation_year_max?: number | null
  experience_scope?: 'employment' | 'including_internships'
}
export interface Job {
  id: string; company: string; title: string; description: string; location: string | null
  employment_type: string | null; workplace: string | null; posted_on: string | null; discovered_at: string
  application_url: string | null; application_method: string; availability: string
  requirements: Requirements; match: Match; origins: {board: string; source_url: string}[]
}
export interface JobPage { items: Job[]; total: number }
export interface Evidence { id: string; kind: string; label: string; context: string; detail: string; source_ids: string[] }
export interface FormAnswer { field: string; answer: string | null }
export interface Message { subject: string; body: string }
export type EvidenceSection = 'skill_ids' | 'experience_ids' | 'project_ids' | 'education_ids' | 'certification_ids'
export type DraftPlan = { resume: Record<EvidenceSection, string[]> & {detail: 'concise' | 'full'}; message: {focus_ids: string[]; greeting: 'hiring_team' | 'recruiting_team'} }
export interface Version {
  number: number; origin: string; reused_standard_resume: boolean; plan: DraftPlan
  materials: { email: Message; cover_letter: Message | null; form_answers: FormAnswer[]; resume: {
    contact: {name: string | null; email: string; phone: string | null}
    sections: {title: string; entries: Evidence[]}[]
  } }
}
export interface Preparation {
  id: string; job_id: string; status: string; error: string | null; approved_version: number | null
  analysis: {title: string; company: string; responsibilities: string[]} | null
  eligibility: Match | null; latest_version: Version | null
  history: {attempt: number; step: string; outcome: string; detail: string; created_at: string}[]
}
export interface ApprovedPreparation { id: string; job_title: string; approved_version: number }
export interface Comparison { unified_diff: string; added_evidence_ids: string[]; removed_evidence_ids: string[]; reordered_sections: string[] }
export interface Attachment { filename: string; size: number; sha256: string }
export interface Delivery {
  id: string; channel: 'gmail' | 'manual'; preparation_id: string; resume_version: number
  sender: string | null; recipient: string | null; subject: string | null; body: string | null
  application_url: string | null; attachment: Attachment; cover_letter_attachment: Attachment | null
  cover_letter: string | null; form_answers: FormAnswer[]
}
export interface Application {
  id: string; job_id: string; job_title: string | null; company: string | null; status: string
  approved_draft_id: string | null; submitted_at: string | null
  submission_source: string | null; submission_reference: string | null; interview_at: string | null
  draft: Delivery | null; created_at: string
  latest_attempt: {number: number; outcome: string; error_code: string | null; retry_at: string | null; message_id: string; provider_message_id: string | null} | null
}
export interface Audit { action: string; after: string; detail: string; created_at: string }
export interface Group { label: string; count: number }
export interface Analytics {
  start: string; end: string; discovered: number; eligible: number; candidate_shortlisted: number; submitted: number
  recruiter_responses: number; assessments: number; interviews: number; rejections: number; offers: number
  response_rate: number | null; interview_conversion_rate: number | null; by_role: Group[]; by_source: Group[]
  activity: {date: string; discovered: number; submitted: number}[]
}
export interface CalendarEvent { application_id: string; kind: 'interview' | 'follow_up'; when: string; title: string; company: string; note: string | null }
export interface Reminder { id: string; application_id: string; remind_at: string; note: string; status: string }
export interface Worker { name: string; status: string; finished_at: string | null }
