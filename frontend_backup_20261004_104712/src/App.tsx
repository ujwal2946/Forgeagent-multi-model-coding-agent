import Editor from "@monaco-editor/react";
import {
  Bot,
  Box,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Code2,
  Download,
  FileCode2,
  FolderOpen,
  LoaderCircle,
  Play,
  Sparkles,
  Terminal,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  createProject,
  getDownloadUrl,
  getProjectStatus,
} from "./api";
import AgentScene from "./components/AgentScene";
import type {
  GeneratedFile,
  ProjectStatus,
} from "./types";

import "./App.css";


const DEFAULT_PROMPT =
  "Create a Python REST API for managing tasks. Include create, list, update and delete operations with validation and automated tests.";


function statusText(
  project: ProjectStatus | null,
): string {
  if (!project) {
    return "Ready";
  }

  if (project.status === "completed") {
    return "Verified";
  }

  if (project.status === "failed") {
    return "Failed";
  }

  if (project.status === "queued") {
    return "Queued";
  }

  return "Building";
}


function findLiveModel(
  project: ProjectStatus | null,
): string {
  if (project?.selected_model) {
    return project.selected_model;
  }

  const event = [...(project?.events ?? [])]
    .reverse()
    .find(
      (item) =>
        item.stage === "model_selected",
    );

  if (!event) {
    return "Waiting for router";
  }

  const match = event.message.match(
    /Selected\s+([^:]+)/,
  );

  return match?.[1]?.trim() ?? "Model selected";
}


function fileIcon(
  file: GeneratedFile,
): string {
  const extension = file.path
    .split(".")
    .pop()
    ?.toLowerCase();

  return extension
    ? extension.slice(0, 3).toUpperCase()
    : "TXT";
}


function App() {
  const [prompt, setPrompt] = useState(
    DEFAULT_PROMPT,
  );

  const [project, setProject] =
    useState<ProjectStatus | null>(null);

  const [
    activeFilePath,
    setActiveFilePath,
  ] = useState<string | null>(null);

  const [submitting, setSubmitting] =
    useState(false);

  const [
    requestError,
    setRequestError,
  ] = useState<string | null>(null);

  const activeFile = useMemo(
    () =>
      project?.files.find(
        (file) =>
          file.path === activeFilePath,
      ) ??
      project?.files[0] ??
      null,
    [
      project?.files,
      activeFilePath,
    ],
  );

  const isWorking =
    submitting ||
    project?.status === "queued" ||
    project?.status === "running";

  const jobId = project?.job_id;
  const jobStatus = project?.status;

  useEffect(() => {
    if (
      !jobId ||
      !jobStatus ||
      !["queued", "running"].includes(
        jobStatus,
      )
    ) {
      return;
    }

    const pollingJobId = jobId;

    let cancelled = false;
    let timer: number | undefined;

    async function pollProject() {
      try {
        const updated =
          await getProjectStatus(
            pollingJobId,
          );

        if (cancelled) {
          return;
        }

        setProject(updated);

        setActiveFilePath(
          (currentPath) => {
            if (currentPath) {
              return currentPath;
            }

            return (
              updated.files[0]?.path ??
              null
            );
          },
        );

        if (
          updated.status === "queued" ||
          updated.status === "running"
        ) {
          timer = window.setTimeout(
            pollProject,
            2000,
          );
        }
      } catch (error) {
        if (cancelled) {
          return;
        }

        setRequestError(
          error instanceof Error
            ? error.message
            : "Could not retrieve project status.",
        );
      }
    }

    timer = window.setTimeout(
      pollProject,
      2000,
    );

    return () => {
      cancelled = true;

      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [jobId, jobStatus]);

  async function handleGenerate() {
    const cleanedPrompt = prompt.trim();

    if (cleanedPrompt.length < 5) {
      setRequestError(
        "Describe the project you want to generate.",
      );
      return;
    }

    setSubmitting(true);
    setRequestError(null);
    setProject(null);
    setActiveFilePath(null);

    try {
      const created =
        await createProject(cleanedPrompt);

      const initialStatus =
        await getProjectStatus(
          created.job_id,
        );

      setProject(initialStatus);
    } catch (error) {
      setRequestError(
        error instanceof Error
          ? error.message
          : "Project generation could not start.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  function handleDownload() {
    if (
      !project ||
      project.status !== "completed"
    ) {
      return;
    }

    window.location.href =
      getDownloadUrl(project.job_id);
  }

  const terminalOutput = [
    project?.execution_stdout,
    project?.execution_stderr,
    project?.error,
  ]
    .filter(Boolean)
    .join("\n");

  return (
    <main className="app-shell">
      <div className="background-grid" />
      <div className="background-glow glow-one" />
      <div className="background-glow glow-two" />

      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Code2 size={21} />
          </div>

          <div>
            <div className="brand-name">
              FORGE<span>AGENT</span>
            </div>

            <div className="brand-caption">
              Multi-model autonomous development
            </div>
          </div>
        </div>

        <div className="system-status">
          <span className="status-dot" />
          Local AI system
          <span className="status-divider" />
          Ollama + Docker
        </div>
      </header>

      <section className="hero">
        <div className="hero-copy">
          <div className="eyebrow">
            <Sparkles size={14} />
            Intelligent model routing
          </div>

          <h1>
            Describe it.
            <span>
              Watch agents build it.
            </span>
          </h1>

          <p>
            Enter a software requirement.
            Specialized agents plan, generate,
            test and repair the project using
            local AI models.
          </p>
        </div>

        <div className="scene-panel">
          <AgentScene
            activeStage={
              project?.current_stage ?? ""
            }
            completed={
              project?.status ===
              "completed"
            }
            failed={
              project?.status === "failed"
            }
          />
        </div>
      </section>

      <section className="prompt-panel glass-panel">
        <div className="prompt-heading">
          <div>
            <span className="section-kicker">
              PROJECT PROMPT
            </span>

            <h2>
              What should the agents create?
            </h2>
          </div>

          <div className="model-badge">
            <Bot size={15} />
            {findLiveModel(project)}
          </div>
        </div>

        <textarea
          value={prompt}
          onChange={(event) =>
            setPrompt(event.target.value)
          }
          placeholder={
            "Describe your application, " +
            "language, stack, features and " +
            "constraints..."
          }
          disabled={isWorking}
        />

        <div className="prompt-footer">
          <span>
            {prompt.length.toLocaleString()}{" "}
            characters
          </span>

          <button
            className="generate-button"
            type="button"
            onClick={handleGenerate}
            disabled={isWorking}
          >
            {isWorking ? (
              <>
                <LoaderCircle
                  className="spin"
                  size={18}
                />
                Agents working
              </>
            ) : (
              <>
                <Play
                  size={17}
                  fill="currentColor"
                />
                Generate project
              </>
            )}
          </button>
        </div>

        {requestError && (
          <div className="error-banner">
            <CircleAlert size={17} />
            {requestError}
          </div>
        )}
      </section>

      {project && (
        <>
          <section className="metrics-row">
            <article className="metric-card">
              <span>STATUS</span>

              <strong>
                {statusText(project)}
              </strong>
            </article>

            <article className="metric-card">
              <span>MODEL</span>

              <strong>
                {findLiveModel(project)}
              </strong>
            </article>

            <article className="metric-card">
              <span>FILES</span>

              <strong>
                {project.files.length}
              </strong>
            </article>

            <article className="metric-card">
              <span>DEBUG ATTEMPTS</span>

              <strong>
                {project.debugger_attempts}
              </strong>
            </article>
          </section>

          <section className="workspace">
            <aside className="file-panel glass-panel">
              <div className="panel-title">
                <FolderOpen size={16} />
                Project files
              </div>

              <div className="file-list">
                {project.files.length ===
                  0 && (
                  <div className="empty-state">
                    Files will appear after
                    verification.
                  </div>
                )}

                {project.files.map(
                  (file) => (
                    <button
                      type="button"
                      key={file.path}
                      className={
                        activeFile?.path ===
                        file.path
                          ? "file-item active"
                          : "file-item"
                      }
                      onClick={() =>
                        setActiveFilePath(
                          file.path,
                        )
                      }
                    >
                      <span className="file-type">
                        {fileIcon(file)}
                      </span>

                      <span className="file-name">
                        {file.path}
                      </span>

                      <ChevronRight
                        size={14}
                      />
                    </button>
                  ),
                )}
              </div>
            </aside>

            <section className="editor-panel glass-panel">
              <div className="editor-header">
                <div className="editor-file">
                  <FileCode2 size={16} />

                  {activeFile?.path ??
                    "Waiting for generated code"}
                </div>

                {project.status ===
                  "completed" && (
                  <button
                    type="button"
                    className="download-button"
                    onClick={handleDownload}
                  >
                    <Download size={15} />
                    Download ZIP
                  </button>
                )}
              </div>

              <div className="editor-container">
                {activeFile ? (
                  <Editor
                    height="100%"
                    theme="vs-dark"
                    language={
                      activeFile.language
                    }
                    value={
                      activeFile.content
                    }
                    options={{
                      readOnly: true,
                      minimap: {
                        enabled: false,
                      },
                      fontSize: 14,
                      lineHeight: 22,
                      fontFamily:
                        "'JetBrains Mono', " +
                        "'Cascadia Code', " +
                        "monospace",
                      padding: {
                        top: 18,
                      },
                      scrollBeyondLastLine:
                        false,
                      automaticLayout: true,
                      wordWrap: "on",
                    }}
                  />
                ) : (
                  <div className="editor-placeholder">
                    <LoaderCircle
                      className={
                        isWorking
                          ? "spin"
                          : ""
                      }
                      size={30}
                    />

                    <span>
                      {isWorking
                        ? project.current_message
                        : "No generated code available"}
                    </span>
                  </div>
                )}
              </div>
            </section>

            <aside className="activity-panel glass-panel">
              <div className="panel-title">
                <Box size={16} />
                Agent activity
              </div>

              <div className="activity-list">
                {project.events.map(
                  (event, index) => {
                    const isLast =
                      index ===
                      project.events.length -
                        1;

                    const isActive =
                      isLast &&
                      project.status ===
                        "running";

                    return (
                      <div
                        className="activity-item"
                        key={
                          `${event.stage}-` +
                          index
                        }
                      >
                        <div
                          className={
                            isActive
                              ? "activity-icon active"
                              : "activity-icon complete"
                          }
                        >
                          {isActive ? (
                            <LoaderCircle
                              className="spin"
                              size={14}
                            />
                          ) : (
                            <CheckCircle2
                              size={14}
                            />
                          )}
                        </div>

                        <div>
                          <strong>
                            {event.stage.replaceAll(
                              "_",
                              " ",
                            )}
                          </strong>

                          <p>
                            {event.message}
                          </p>
                        </div>
                      </div>
                    );
                  },
                )}
              </div>
            </aside>
          </section>

          <section className="terminal-panel glass-panel">
            <div className="terminal-header">
              <div>
                <Terminal size={16} />
                Execution output
              </div>

              <span
                className={
                  `terminal-status ` +
                  project.status
                }
              >
                {project.status}
              </span>
            </div>

            <pre>
              {terminalOutput ||
                (isWorking
                  ? `> ${project.current_message}`
                  : "> Waiting for execution output...")}
            </pre>
          </section>
        </>
      )}

      <footer>
        Local-first coding intelligence ·
        No paid API required
      </footer>
    </main>
  );
}

export default App;