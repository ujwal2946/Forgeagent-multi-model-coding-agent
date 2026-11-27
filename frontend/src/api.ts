import type {
  AnalyticsSummary,
  Experiment,
  ExperimentCreateRequest,
  ExperimentCreateResponse,
  ExportKind,
  ModelListResponse,
  ProjectCreateRequest,
  ProjectCreateResponse,
  ProjectDocumentation,
  ProjectQuality,
  ProjectStatus,
  RequestedExecutionMode,
  SystemReadiness,
} from "./types";


const API_BASE_URL =
  import.meta.env
    .VITE_API_BASE_URL
    ?.trim() ||
  "http://127.0.0.1:8000";


type UnknownObject =
  Record<string, unknown>;


function isObject(
  value: unknown,
): value is UnknownObject {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  );
}


async function readErrorMessage(
  response: Response,
): Promise<string> {
  try {
    const data: unknown =
      await response.json();

    if (!isObject(data)) {
      return (
        `Request failed with status ` +
        `${response.status}.`
      );
    }

    if (
      typeof data.detail ===
      "string"
    ) {
      return data.detail;
    }

    if (
      Array.isArray(data.detail)
    ) {
      return data.detail
        .map((item) => {
          if (
            isObject(item) &&
            typeof item.msg ===
              "string"
          ) {
            return item.msg;
          }

          return "Validation error";
        })
        .join(", ");
    }

    if (
      typeof data.message ===
      "string"
    ) {
      return data.message;
    }

    if (
      typeof data.error ===
      "string"
    ) {
      return data.error;
    }
  } catch {
    // Response was not JSON.
  }

  return (
    `Request failed with status ` +
    `${response.status}.`
  );
}


async function requestJson<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(
    `${API_BASE_URL}${path}`,
    {
      ...options,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...options.headers,
      },
    },
  );

  if (!response.ok) {
    throw new Error(
      await readErrorMessage(
        response,
      ),
    );
  }

  return (
    await response.json()
  ) as T;
}


function normalizeProject(
  project: ProjectStatus,
): ProjectStatus {
  const candidates =
    project.model_candidates ??
    project.candidates ??
    [];

  return {
    ...project,
    prompt: project.prompt ?? "",
    current_stage:
      project.current_stage ??
      "queued",
    current_message:
      project.current_message ??
      "Waiting for agents...",
    requested_models:
      project.requested_models ?? [],
    participating_models:
      project.participating_models ?? [],
    candidates,
    model_candidates: candidates,
    implementation_steps:
      project.implementation_steps ?? [],
    files: project.files ?? [],
    events: project.events ?? [],
    execution_stdout:
      project.execution_stdout ?? "",
    execution_stderr:
      project.execution_stderr ?? "",
    original_execution_stdout:
      project.original_execution_stdout ?? "",
    original_execution_stderr:
      project.original_execution_stderr ?? "",
    preview_available:
      project.preview_available ?? false,
    debugger_attempts:
      project.debugger_attempts ?? 0,
    test_repair_attempts:
      project.test_repair_attempts ?? 0,
    download_available:
      project.download_available ??
      project.success === true,
  };
}


async function downloadResponse(
  path: string,
  filename: string,
): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}${path}`,
    {
      method: "GET",
    },
  );

  if (!response.ok) {
    throw new Error(
      await readErrorMessage(
        response,
      ),
    );
  }

  const blob =
    await response.blob();

  const objectUrl =
    URL.createObjectURL(blob);

  const link =
    document.createElement("a");

  link.href = objectUrl;
  link.download = filename;

  document.body.appendChild(
    link,
  );

  link.click();
  link.remove();

  URL.revokeObjectURL(
    objectUrl,
  );
}


export function getApiBaseUrl():
string {
  return API_BASE_URL;
}


export async function checkApiHealth():
Promise<boolean> {
  try {
    const response = await fetch(
      `${API_BASE_URL}/api/health`,
      {
        method: "GET",
        cache: "no-store",
      },
    );

    return response.ok;
  } catch {
    return false;
  }
}


export async function getSystemReadiness():
Promise<SystemReadiness> {
  return requestJson<SystemReadiness>(
    "/api/system/readiness",
  );
}


export async function getAvailableModels():
Promise<ModelListResponse> {
  return requestJson<ModelListResponse>(
    "/api/models",
  );
}


export async function createProject(
  prompt: string,
  executionMode:
    RequestedExecutionMode =
      "auto",
  maxDebugAttempts = 2,
  maxTestRepairAttempts = 3,
  selectedModels: string[] = [],
): Promise<ProjectCreateResponse> {
  const cleanPrompt =
    prompt.trim();

  if (!cleanPrompt) {
    throw new Error(
      "Please enter a project requirement.",
    );
  }

  const uniqueModels = [
    ...new Set(
      selectedModels
        .map((model) =>
          model.trim(),
        )
        .filter(Boolean),
    ),
  ];

  if (
    executionMode === "custom" &&
    uniqueModels.length === 0
  ) {
    throw new Error(
      "Select at least one model " +
      "for Custom mode.",
    );
  }

  if (
    uniqueModels.length > 4
  ) {
    throw new Error(
      "A maximum of four models " +
      "can be selected.",
    );
  }

  const body:
    ProjectCreateRequest = {
      prompt: cleanPrompt,
      execution_mode:
        executionMode,
      selected_models:
        uniqueModels,
      max_debug_attempts:
        maxDebugAttempts,
      max_test_repair_attempts:
        maxTestRepairAttempts,
    };

  return requestJson<
    ProjectCreateResponse
  >(
    "/api/projects",
    {
      method: "POST",
      headers: {
        "Content-Type":
          "application/json",
      },
      body: JSON.stringify(body),
    },
  );
}


export async function getProjectStatus(
  jobId: string,
): Promise<ProjectStatus> {
  const cleanJobId =
    jobId.trim();

  if (!cleanJobId) {
    throw new Error(
      "A project job ID is required.",
    );
  }

  const project =
    await requestJson<ProjectStatus>(
      "/api/projects/" +
      encodeURIComponent(
        cleanJobId,
      ),
    );

  return normalizeProject(
    project,
  );
}


export async function retryProjectVerification(
  jobId: string,
): Promise<ProjectCreateResponse> {
  const cleanJobId = jobId.trim();
  if (!cleanJobId) {
    throw new Error("A project job ID is required.");
  }
  return requestJson<ProjectCreateResponse>(
    "/api/projects/" + encodeURIComponent(cleanJobId) + "/verify",
    { method: "POST" },
  );
}


export async function getProjectHistory():
Promise<ProjectStatus[]> {
  const projects =
    await requestJson<
      ProjectStatus[]
    >(
      "/api/projects",
    );

  return projects.map(
    normalizeProject,
  );
}


export function getProjectDownloadUrl(
  jobId: string,
): string {
  return (
    `${API_BASE_URL}/api/projects/` +
    `${encodeURIComponent(jobId)}` +
    "/download"
  );
}


export function getProjectPreviewUrl(
  jobId: string,
  filePath = "index.html",
): string {
  const encodedPath = filePath
    .split("/")
    .map((part) => encodeURIComponent(part))
    .join("/");

  return (
    `${API_BASE_URL}/api/projects/` +
    `${encodeURIComponent(jobId)}/preview/` +
    encodedPath
  );
}


export async function checkProjectPreview(
  jobId: string,
): Promise<void> {
  const response = await fetch(
    getProjectPreviewUrl(jobId),
    {
      method: "GET",
      cache: "no-store",
    },
  );

  if (!response.ok) {
    throw new Error(
      await readErrorMessage(response),
    );
  }
}


export async function downloadProject(
  jobId: string,
): Promise<void> {
  await downloadResponse(
    "/api/projects/" +
      encodeURIComponent(jobId) +
      "/download",
    "forge-agent-project-" +
      jobId.slice(0, 8) +
      ".zip",
  );
}


export async function getProjectQuality(
  jobId: string,
): Promise<ProjectQuality> {
  return requestJson<ProjectQuality>(
    "/api/projects/" +
      encodeURIComponent(jobId) +
      "/quality",
  );
}


export async function getProjectDocumentation(
  jobId: string,
): Promise<ProjectDocumentation> {
  return requestJson<
    ProjectDocumentation
  >(
    "/api/projects/" +
      encodeURIComponent(jobId) +
      "/documentation",
  );
}


export async function downloadProjectDocumentation(
  jobId: string,
): Promise<void> {
  await downloadResponse(
    "/api/projects/" +
      encodeURIComponent(jobId) +
      "/documentation/download",
    "README.md",
  );
}


export async function getAnalyticsSummary():
Promise<AnalyticsSummary> {
  return requestJson<
    AnalyticsSummary
  >(
    "/api/analytics/summary",
  );
}


export async function createExperiment(
  request:
    ExperimentCreateRequest,
): Promise<ExperimentCreateResponse> {
  return requestJson<
    ExperimentCreateResponse
  >(
    "/api/experiments",
    {
      method: "POST",
      headers: {
        "Content-Type":
          "application/json",
      },
      body: JSON.stringify(
        request,
      ),
    },
  );
}


export async function getExperiment(
  experimentId: string,
): Promise<Experiment> {
  return requestJson<Experiment>(
    "/api/experiments/" +
      encodeURIComponent(
        experimentId,
      ),
  );
}


export async function getExperiments():
Promise<Experiment[]> {
  return requestJson<Experiment[]>(
    "/api/experiments",
  );
}


export function getExportUrl(
  kind: ExportKind,
): string {
  const paths:
    Record<ExportKind, string> = {
      projects:
        "/api/exports/projects.csv",
      experiments:
        "/api/exports/experiments.csv",
      models:
        "/api/exports/models.csv",
      research:
        "/api/exports/research-data.json",
    };

  return (
    API_BASE_URL +
    paths[kind]
  );
}


export async function downloadExport(
  kind: ExportKind,
): Promise<void> {
  const settings:
    Record<
      ExportKind,
      {
        path: string;
        filename: string;
      }
    > = {
      projects: {
        path:
          "/api/exports/projects.csv",
        filename:
          "forge-agent-projects.csv",
      },
      experiments: {
        path:
          "/api/exports/experiments.csv",
        filename:
          "forge-agent-experiments.csv",
      },
      models: {
        path:
          "/api/exports/models.csv",
        filename:
          "forge-agent-model-performance.csv",
      },
      research: {
        path:
          "/api/exports/research-data.json",
        filename:
          "forge-agent-research-data.json",
      },
    };

  const selected =
    settings[kind];

  await downloadResponse(
    selected.path,
    selected.filename,
  );
}
