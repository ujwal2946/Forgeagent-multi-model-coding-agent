import type {
  CreateProjectResponse,
  ProjectStatus,
} from "./types";

export const API_URL =
  import.meta.env.VITE_API_URL ??
  "http://127.0.0.1:8000";

async function readError(
  response: Response,
): Promise<string> {
  try {
    const data = await response.json();

    if (typeof data.detail === "string") {
      return data.detail;
    }

    return JSON.stringify(data.detail ?? data);
  } catch {
    return `Request failed with status ${response.status}`;
  }
}

export async function createProject(
  prompt: string,
): Promise<CreateProjectResponse> {
  const response = await fetch(
    `${API_URL}/api/projects`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        prompt,
        max_debug_attempts: 2,
      }),
    },
  );

  if (!response.ok) {
    throw new Error(await readError(response));
  }

  return response.json();
}

export async function getProjectStatus(
  jobId: string,
): Promise<ProjectStatus> {
  const response = await fetch(
    `${API_URL}/api/projects/${jobId}`,
  );

  if (!response.ok) {
    throw new Error(await readError(response));
  }

  return response.json();
}

export function getDownloadUrl(
  jobId: string,
): string {
  return `${API_URL}/api/projects/${jobId}/download`;
}