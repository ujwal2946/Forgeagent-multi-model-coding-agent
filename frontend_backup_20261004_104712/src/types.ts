export type JobStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed";


export interface AgentEvent {
  stage: string;
  message: string;
}


export interface GeneratedFile {
  path: string;
  content: string;
  language: string;
}


export interface ModelCandidate {
  model_id: string;
  display_name: string;
  provider: string;
  role: string;
  success: boolean;
  duration_seconds: number;
  validation_score: number;
  validation_issues: string[];
  error: string | null;
}


export interface CreateProjectResponse {
  job_id: string;
  status: JobStatus;
  message: string;
}


export interface ProjectStatus {
  job_id: string;
  status: JobStatus;

  current_stage: string;
  current_message: string;

  success: boolean | null;

  selected_model: string | null;
  selected_model_name: string | null;

  routing_reason: string | null;
  selection_reason: string | null;

  participating_models: string[];
  model_candidates: ModelCandidate[];

  project_directory: string | null;

  debugger_attempts: number;

  implementation_steps: string[];
  files: GeneratedFile[];
  events: AgentEvent[];

  execution_stdout: string;
  execution_stderr: string;

  error: string | null;
}