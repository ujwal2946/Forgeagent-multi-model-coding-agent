export type RequestedExecutionMode =
  | "auto"
  | "instant"
  | "quick"
  | "balanced"
  | "full"
  | "custom";

export type ExecutionMode =
  | "instant"
  | "quick"
  | "balanced"
  | "full"
  | "custom";

export type VerificationLevel =
  | "automated_tests"
  | "static_browser_smoke";

export type JobStatus =
  | "queued"
  | "running"
  | "completed"
  | "verification_failed"
  | "execution_unsupported"
  | "generation_failed"
  | "interrupted"
  | "failed";

export interface ProjectCreateRequest {
  prompt: string;
  execution_mode: RequestedExecutionMode;
  selected_models: string[];
  max_debug_attempts: number;
  max_test_repair_attempts: number;
}

export interface ProjectCreateResponse {
  job_id: string;
  status: JobStatus;
  message: string;
}

export interface GeneratedFile {
  path: string;
  content: string;
  language: string;
}

export type ProjectFile =
  GeneratedFile;

export interface AgentEvent {
  stage: string;
  message: string;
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
  files: GeneratedFile[];
  error: string | null;
  failure_type: string | null;
  recovery_model_id: string | null;
  recovery_attempts: number;
}

export interface AvailableModel {
  model_id: string;
  display_name: string;
  provider: string;
  tier: string;
  primary_role: string;
  installed: boolean;
  priority: number;
}

export interface ModelListResponse {
  models: AvailableModel[];
  maximum_selected_models: number;
}

export interface ProjectStatus {
  job_id: string;
  prompt: string;
  status: JobStatus;
  current_stage: string;
  current_message: string;
  created_at: string | null;
  updated_at: string | null;
  success: boolean | null;
  requested_execution_mode:
    RequestedExecutionMode;
  requested_models: string[];
  execution_mode:
    ExecutionMode | null;
  selected_model: string | null;
  selected_model_name: string | null;
  routing_reason: string | null;
  selection_reason: string | null;
  participating_models: string[];
  candidates: ModelCandidate[];
  model_candidates: ModelCandidate[];
  project_directory: string | null;
  preview_available: boolean;
  debugger_attempts: number;
  test_repair_attempts: number;
  implementation_steps: string[];
  files: GeneratedFile[];
  events: AgentEvent[];
  execution_stdout: string;
  execution_stderr: string;
  original_execution_stdout: string;
  original_execution_stderr: string;
  verification_level: VerificationLevel | null;
  verification_message: string | null;
  download_available: boolean;
  download_url: string | null;
  error: string | null;
}

export type ReadinessStatus =
  | "ready"
  | "warning"
  | "error";

export interface ReadinessCheck {
  name: string;
  status: ReadinessStatus;
  required: boolean;
  message: string;
  details: Record<string, unknown>;
}

export interface SystemReadiness {
  ready: boolean;
  status: "ready" | "not_ready";
  checked_at: string;
  error_count: number;
  warning_count: number;
  installed_model_count: number;
  installed_models: string[];
  checks: ReadinessCheck[];
}

export interface QualityIssue {
  severity?: string;
  category?: string;
  file?: string;
  line?: number;
  message?: string;
  recommendation?: string;
  [key: string]: unknown;
}

export interface ProjectQuality {
  job_id: string;
  status: string | null;
  selected_model: string | null;
  selected_model_name: string | null;
  score: number;
  grade: string;
  issues?: QualityIssue[];
  recommendations?: string[];
  metrics?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface ProjectDocumentation {
  job_id: string;
  status: string | null;
  success: boolean | null;
  download_url: string;
  filename: string;
  project_title: string;
  generated_at: string;
  languages: string[];
  file_count: number;
  quality_score: number | null;
  quality_grade: string | null;
  content: string;
}

export interface ModelPerformance {
  model_id: string;
  display_name: string;
  selected_projects: number;
  successful_projects: number;
  failed_projects: number;
  selected_success_rate: number;
  average_debugger_attempts: number;
  average_test_repair_attempts: number;
  candidate_runs: number;
  valid_candidates: number;
  invalid_candidates: number;
  candidate_validity_rate: number;
  average_candidate_duration_seconds: number;
  average_validation_score: number;
}

export interface AnalyticsSummary {
  generated_at: string;
  total_projects: number;
  terminal_projects: number;
  successful_projects: number;
  failed_projects: number;
  success_rate_percent: number;
  verified_test_pass_rate_percent: number;
  status_counts: Record<string, number>;
  average_duration_seconds: number;
  total_debugger_attempts: number;
  total_test_repair_attempts: number;
  projects_requiring_correction: number;
  successful_corrections: number;
  self_correction_success_rate_percent: number;
  execution_mode_usage: Record<string, number>;
  failure_types: Record<string, number>;
  model_performance: ModelPerformance[];
  metric_notes: Record<string, string>;
}

export interface ExperimentRunResult {
  job_id: string;
  status: string;
  success: boolean;
  selected_model: string | null;
  selected_model_name: string | null;
  execution_mode: ExecutionMode | null;
  participating_models: string[];
  candidate_count: number;
  successful_candidate_count: number;
  debugger_attempts: number;
  test_repair_attempts: number;
  measured_duration_seconds: number;
  stored_duration_seconds: number | null;
  execution_stdout: string;
  execution_stderr: string;
  error: string | null;
  download_url: string | null;
}

export interface ExperimentComparison {
  winner: string;
  baseline_success: boolean;
  proposed_success: boolean;
  success_difference: number;
  baseline_duration_seconds: number;
  proposed_duration_seconds: number;
  seconds_saved_by_proposed: number;
  proposed_duration_change_percent: number;
  baseline_total_repairs: number;
  proposed_total_repairs: number;
  repairs_saved_by_proposed: number;
  baseline_model_count: number;
  proposed_model_count: number;
  conclusion: string;
  research_note: string;
}

export interface Experiment {
  experiment_id: string;
  prompt: string;
  status: JobStatus;
  comparison_completed: boolean;
  current_stage: string;
  current_message: string;
  baseline_model: string;
  proposed_mode:
    | "auto"
    | "quick"
    | "balanced"
    | "full";
  max_debug_attempts: number;
  max_test_repair_attempts: number;
  baseline_job_id: string | null;
  proposed_job_id: string | null;
  baseline_result:
    ExperimentRunResult | null;
  proposed_result:
    ExperimentRunResult | null;
  comparison:
    ExperimentComparison | null;
  events: AgentEvent[];
  error: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ExperimentCreateRequest {
  prompt: string;
  baseline_model: string;
  proposed_mode:
    | "auto"
    | "quick"
    | "balanced"
    | "full";
  max_debug_attempts: number;
  max_test_repair_attempts: number;
}

export interface ExperimentCreateResponse {
  experiment_id: string;
  status: JobStatus;
  message: string;
}

export type ExportKind =
  | "projects"
  | "experiments"
  | "models"
  | "research";
