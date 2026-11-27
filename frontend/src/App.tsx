import {
  useEffect,
  useState,
} from "react";

import Editor from "@monaco-editor/react";

import {
  Activity,
  ArrowLeft,
  Beaker,
  Bot,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Code2,
  Download,
  Eye,
  FileCode2,
  FlaskConical,
  FolderGit2,
  Gauge,
  Layers3,
  LoaderCircle,
  Menu,
  Play,
  RefreshCw,
  Rocket,
  ServerCog,
  ShieldCheck,
  Sparkles,
  Terminal,
  X,
  Zap,
} from "lucide-react";

import {
  createExperiment,
  createProject,
  checkProjectPreview,
  downloadExport,
  downloadProject,
  downloadProjectDocumentation,
  getAnalyticsSummary,
  getAvailableModels,
  getExperiment,
  getExperiments,
  getProjectDocumentation,
  getProjectHistory,
  getProjectQuality,
  getProjectPreviewUrl,
  getProjectStatus,
  getSystemReadiness,
  retryProjectVerification,
} from "./api";

import AgentScene from "./components/AgentScene";

import {
  notifyProjectFinished,
  prepareNotifications,
} from "./notifications";

import type {
  AnalyticsSummary,
  AvailableModel,
  Experiment,
  ExportKind,
  GeneratedFile,
  ProjectDocumentation,
  ProjectQuality,
  ProjectStatus,
  RequestedExecutionMode,
  SystemReadiness,
} from "./types";

import "./App.css";


type AppView =
  | "build"
  | "projects"
  | "research"
  | "system"
  | "workspace";

type WorkspaceTab =
  | "code"
  | "preview"
  | "overview"
  | "activity"
  | "models"
  | "tests";


const SAMPLE_PROMPT =
  "Create a Python command-line expense tracker. " +
  "Users must be able to add, list and delete expenses. " +
  "Store expenses in JSON, validate invalid amounts and " +
  "include automated tests.";


const MODE_OPTIONS: Array<{
  value: RequestedExecutionMode;
  label: string;
  description: string;
  badge: string;
}> = [
  {
    value: "auto",
    label: "Auto route",
    description:
      "The router chooses the right speed and model team.",
    badge: "Recommended",
  },
  {
    value: "instant",
    label: "Instant",
    description:
      "One lightweight model for a focused task.",
    badge: "1 model",
  },
  {
    value: "quick",
    label: "Quick",
    description:
      "Two fast candidates with deterministic selection.",
    badge: "2 models",
  },
  {
    value: "balanced",
    label: "Balanced",
    description:
      "Two candidates with a second batch reserved for recovery.",
    badge: "2 at once",
  },
  {
    value: "full",
    label: "Full ensemble",
    description:
      "Four participating models, capped at two running at once.",
    badge: "4 participate",
  },
  {
    value: "custom",
    label: "Custom",
    description:
      "Choose up to four local models; at most two run at once.",
    badge: "Manual",
  },
];


function isRunning(
  status: string,
): boolean {
  return (
    status === "queued" ||
    status === "running"
  );
}


function isFinished(
  status: string,
): boolean {
  return (
    status === "completed" ||
    status === "verification_failed" ||
    status === "execution_unsupported" ||
    status === "generation_failed" ||
    status === "interrupted" ||
    status === "failed"
  );
}


function formatDate(
  value: string | null | undefined,
): string {
  if (!value) {
    return "Just now";
  }

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return date.toLocaleString();
}


function shortText(
  value: string,
  maximum = 78,
): string {
  const normalized =
    value.replace(/\s+/g, " ").trim();

  if (!normalized) {
    return "Untitled project";
  }

  if (
    normalized.length <= maximum
  ) {
    return normalized;
  }

  return (
    normalized.slice(
      0,
      maximum - 3,
    ) + "..."
  );
}


function languageForFile(
  file: GeneratedFile | undefined,
): string {
  if (!file) {
    return "plaintext";
  }

  const aliases:
    Record<string, string> = {
      py: "python",
      js: "javascript",
      jsx: "javascript",
      ts: "typescript",
      tsx: "typescript",
      md: "markdown",
      txt: "plaintext",
      text: "plaintext",
      yml: "yaml",
    };

  const language =
    file.language.toLowerCase();

  return aliases[language] ?? language;
}


function statusLabel(
  project: ProjectStatus,
): string {
  if (
    project.status === "completed" &&
    project.success
  ) {
    if (
      project.verification_level ===
      "static_browser_smoke"
    ) {
      return "Browser smoke passed";
    }

    return "Verified";
  }

  if (project.status === "failed") {
    return "Needs attention";
  }

  if (project.status === "verification_failed") {
    return "Verification failed";
  }

  if (project.status === "execution_unsupported") {
    return "Execution unsupported";
  }

  if (project.status === "interrupted") {
    return "Interrupted";
  }

  if (project.status === "generation_failed") {
    return "Generation failed";
  }

  if (project.status === "running") {
    return "Agents working";
  }

  return "Queued";
}


function App() {
  const [
    view,
    setView,
  ] = useState<AppView>("build");

  const [
    mobileNavigation,
    setMobileNavigation,
  ] = useState(false);

  const [
    prompt,
    setPrompt,
  ] = useState(SAMPLE_PROMPT);

  const [
    requestedMode,
    setRequestedMode,
  ] = useState<RequestedExecutionMode>(
    "auto",
  );

  const [
    selectedModels,
    setSelectedModels,
  ] = useState<string[]>([]);

  const [
    availableModels,
    setAvailableModels,
  ] = useState<AvailableModel[]>([]);

  const [
    maximumModels,
    setMaximumModels,
  ] = useState(4);

  const [
    readiness,
    setReadiness,
  ] = useState<SystemReadiness | null>(
    null,
  );

  const [
    history,
    setHistory,
  ] = useState<ProjectStatus[]>([]);

  const [
    project,
    setProject,
  ] = useState<ProjectStatus | null>(
    null,
  );

  const [
    selectedFilePath,
    setSelectedFilePath,
  ] = useState("");

  const [
    workspaceTab,
    setWorkspaceTab,
  ] = useState<WorkspaceTab>(
    "code",
  );

  const [
    previewState,
    setPreviewState,
  ] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );

  const [
    previewError,
    setPreviewError,
  ] = useState("");

  const [
    previewRevision,
    setPreviewRevision,
  ] = useState(0);

  const [
    quality,
    setQuality,
  ] = useState<ProjectQuality | null>(
    null,
  );

  const [
    documentation,
    setDocumentation,
  ] = useState<
    ProjectDocumentation | null
  >(null);

  const [
    analytics,
    setAnalytics,
  ] = useState<AnalyticsSummary | null>(
    null,
  );

  const [
    experiments,
    setExperiments,
  ] = useState<Experiment[]>([]);

  const [
    activeExperiment,
    setActiveExperiment,
  ] = useState<Experiment | null>(
    null,
  );

  const [
    experimentPrompt,
    setExperimentPrompt,
  ] = useState(SAMPLE_PROMPT);

  const [
    experimentBaseline,
    setExperimentBaseline,
  ] = useState(
    "qwen2.5-coder:3b",
  );

  const [
    experimentMode,
    setExperimentMode,
  ] = useState<
    "auto" |
    "quick" |
    "balanced" |
    "full"
  >("auto");

  const [
    submitting,
    setSubmitting,
  ] = useState(false);

  const [
    loadingData,
    setLoadingData,
  ] = useState(true);

  const [
    error,
    setError,
  ] = useState<string | null>(
    null,
  );


  useEffect(() => {
    let active = true;

    void (async () => {
      const results =
        await Promise.allSettled([
          getAvailableModels(),
          getSystemReadiness(),
          getProjectHistory(),
          getAnalyticsSummary(),
          getExperiments(),
        ]);

      if (!active) {
        return;
      }

      const modelsResult =
        results[0];

      if (
        modelsResult.status ===
        "fulfilled"
      ) {
        setAvailableModels(
          modelsResult.value.models,
        );

        setMaximumModels(
          modelsResult.value
            .maximum_selected_models,
        );
      }

      const readinessResult =
        results[1];

      if (
        readinessResult.status ===
        "fulfilled"
      ) {
        setReadiness(
          readinessResult.value,
        );
      }

      const historyResult =
        results[2];

      if (
        historyResult.status ===
        "fulfilled"
      ) {
        setHistory(
          historyResult.value,
        );
      }

      const analyticsResult =
        results[3];

      if (
        analyticsResult.status ===
        "fulfilled"
      ) {
        setAnalytics(
          analyticsResult.value,
        );
      }

      const experimentResult =
        results[4];

      if (
        experimentResult.status ===
        "fulfilled"
      ) {
        setExperiments(
          experimentResult.value,
        );
      }

      setLoadingData(false);
    })();

    return () => {
      active = false;
    };
  }, []);


  useEffect(() => {
    const jobId =
      project?.job_id;

    const currentStatus =
      project?.status;

    if (
      !jobId ||
      !currentStatus ||
      !isRunning(currentStatus)
    ) {
      return;
    }

    let cancelled = false;

    const timer =
      window.setInterval(
        () => {
          void getProjectStatus(
            jobId,
          )
            .then((nextProject) => {
              if (cancelled) {
                return;
              }

              setProject(
                nextProject,
              );

              setHistory(
                (currentHistory) => [
                  nextProject,
                  ...currentHistory.filter(
                    (item) =>
                      item.job_id !==
                      nextProject.job_id,
                  ),
                ],
              );

              if (
                isFinished(
                  nextProject.status,
                )
              ) {
                void Promise.allSettled([
                  getProjectQuality(
                    nextProject.job_id,
                  ),
                  getProjectDocumentation(
                    nextProject.job_id,
                  ),
                  getAnalyticsSummary(),
                ]).then(
                  (results) => {
                    if (cancelled) {
                      return;
                    }

                    if (
                      results[0].status ===
                      "fulfilled"
                    ) {
                      setQuality(
                        results[0].value,
                      );
                    }

                    if (
                      results[1].status ===
                      "fulfilled"
                    ) {
                      setDocumentation(
                        results[1].value,
                      );
                    }

                    if (
                      results[2].status ===
                      "fulfilled"
                    ) {
                      setAnalytics(
                        results[2].value,
                      );
                    }
                  },
                );
              }
            })
            .catch(
              (pollError: unknown) => {
                if (
                  !cancelled &&
                  pollError instanceof Error
                ) {
                  setError(
                    pollError.message,
                  );
                }
              },
            );
        },
        2400,
      );

    return () => {
      cancelled = true;
      window.clearInterval(
        timer,
      );
    };
  }, [
    project?.job_id,
    project?.status,
  ]);


  useEffect(() => {
    if (
      project &&
      isFinished(project.status)
    ) {
      notifyProjectFinished({
        jobId: project.job_id,
        success:
          project.status ===
            "completed" &&
          project.success === true,
        outcome: project.status,
        selectedModel:
          project.selected_model_name,
        error: project.error,
      });
    }
  }, [project]);


  useEffect(() => {
    const experimentId =
      activeExperiment?.experiment_id;

    const experimentStatus =
      activeExperiment?.status;

    if (
      !experimentId ||
      !experimentStatus ||
      !isRunning(experimentStatus)
    ) {
      return;
    }

    let cancelled = false;

    const timer =
      window.setInterval(
        () => {
          void getExperiment(
            experimentId,
          )
            .then(
              (nextExperiment) => {
                if (cancelled) {
                  return;
                }

                setActiveExperiment(
                  nextExperiment,
                );

                setExperiments(
                  (
                    currentExperiments,
                  ) => [
                    nextExperiment,
                    ...currentExperiments.filter(
                      (item) =>
                        item.experiment_id !==
                        nextExperiment
                          .experiment_id,
                    ),
                  ],
                );
              },
            )
            .catch(
              (pollError: unknown) => {
                if (
                  !cancelled &&
                  pollError instanceof Error
                ) {
                  setError(
                    pollError.message,
                  );
                }
              },
            );
        },
        5000,
      );

    return () => {
      cancelled = true;
      window.clearInterval(
        timer,
      );
    };
  }, [
    activeExperiment?.experiment_id,
    activeExperiment?.status,
  ]);


  const selectedFile =
    project?.files.find(
      (file) =>
        file.path ===
        selectedFilePath,
    ) ??
    project?.files[0];


  function navigate(
    nextView: AppView,
  ): void {
    setView(nextView);
    setMobileNavigation(false);
    setError(null);
  }


  function toggleModel(
    modelId: string,
  ): void {
    setSelectedModels(
      (currentModels) => {
        if (
          currentModels.includes(
            modelId,
          )
        ) {
          return currentModels.filter(
            (item) =>
              item !== modelId,
          );
        }

        if (
          currentModels.length >=
          maximumModels
        ) {
          setError(
            `Select a maximum of ` +
            `${maximumModels} models.`,
          );

          return currentModels;
        }

        setError(null);

        return [
          ...currentModels,
          modelId,
        ];
      },
    );
  }


  async function submitProject():
  Promise<void> {
    if (!prompt.trim()) {
      setError(
        "Describe the project you want to build.",
      );
      return;
    }

    if (
      requestedMode === "custom" &&
      selectedModels.length === 0
    ) {
      setError(
        "Select at least one model for Custom mode.",
      );
      return;
    }

    setSubmitting(true);
    setError(null);

    prepareNotifications();

    try {
      const created =
        await createProject(
          prompt,
          requestedMode,
          2,
          3,
          selectedModels,
        );

      const initialProject =
        await getProjectStatus(
          created.job_id,
        );

      setProject(
        initialProject,
      );

      setSelectedFilePath(
        initialProject.files[0]
          ?.path ?? "",
      );

      setQuality(null);
      setDocumentation(null);
      setPreviewState("idle");
      setPreviewError("");
      setPreviewRevision(0);
      setWorkspaceTab("code");
      setView("workspace");

      setHistory(
        (currentHistory) => [
          initialProject,
          ...currentHistory.filter(
            (item) =>
              item.job_id !==
              initialProject.job_id,
          ),
        ],
      );
    } catch (
      submitError: unknown
    ) {
      setError(
        submitError instanceof Error
          ? submitError.message
          : "Could not start the project.",
      );
    } finally {
      setSubmitting(false);
    }
  }


  async function openProject(
    historyProject: ProjectStatus,
  ): Promise<void> {
    setError(null);

    try {
      const latest =
        await getProjectStatus(
          historyProject.job_id,
        );

      setProject(latest);

      setSelectedFilePath(
        latest.files[0]
          ?.path ?? "",
      );

      setQuality(null);
      setDocumentation(null);
      setPreviewState("idle");
      setPreviewError("");
      setPreviewRevision(0);
      setWorkspaceTab("code");
      setView("workspace");

      if (
        isFinished(latest.status)
      ) {
        const results =
          await Promise.allSettled([
            getProjectQuality(
              latest.job_id,
            ),
            getProjectDocumentation(
              latest.job_id,
            ),
          ]);

        if (
          results[0].status ===
          "fulfilled"
        ) {
          setQuality(
            results[0].value,
          );
        }

        if (
          results[1].status ===
          "fulfilled"
        ) {
          setDocumentation(
            results[1].value,
          );
        }
      }
    } catch (
      openError: unknown
    ) {
      setError(
        openError instanceof Error
          ? openError.message
          : "Could not open the project.",
      );
    }
  }


  async function retryVerification():
  Promise<void> {
    if (!project) {
      return;
    }
    setError(null);
    try {
      await retryProjectVerification(project.job_id);
      const updated = await getProjectStatus(project.job_id);
      setProject(updated);
      setHistory((items) => items.map((item) =>
        item.job_id === updated.job_id ? updated : item,
      ));
      setWorkspaceTab("activity");
    } catch (retryError: unknown) {
      setError(
        retryError instanceof Error
          ? retryError.message
          : "Could not retry saved-project verification.",
      );
    }
  }


  async function refreshPreview():
  Promise<void> {
    if (!project?.preview_available) {
      setPreviewState("error");
      setPreviewError(
        "A supported static website preview is not available for this project.",
      );
      return;
    }

    setWorkspaceTab("preview");
    setPreviewState("loading");
    setPreviewError("");

    try {
      await checkProjectPreview(project.job_id);
      setPreviewRevision((revision) => revision + 1);
    } catch (previewLoadError: unknown) {
      setPreviewState("error");
      setPreviewError(
        previewLoadError instanceof Error
          ? previewLoadError.message
          : "The website preview could not be loaded.",
      );
    }
  }


  async function refreshReadiness():
  Promise<void> {
    setError(null);

    try {
      setReadiness(
        await getSystemReadiness(),
      );
    } catch (
      readinessError: unknown
    ) {
      setError(
        readinessError instanceof Error
          ? readinessError.message
          : "Readiness check failed.",
      );
    }
  }


  async function startExperiment():
  Promise<void> {
    setError(null);
    setSubmitting(true);

    try {
      const created =
        await createExperiment({
          prompt:
            experimentPrompt.trim(),
          baseline_model:
            experimentBaseline,
          proposed_mode:
            experimentMode,
          max_debug_attempts: 2,
          max_test_repair_attempts: 3,
        });

      const experiment =
        await getExperiment(
          created.experiment_id,
        );

      setActiveExperiment(
        experiment,
      );

      setExperiments(
        (currentExperiments) => [
          experiment,
          ...currentExperiments,
        ],
      );
    } catch (
      experimentError: unknown
    ) {
      setError(
        experimentError instanceof Error
          ? experimentError.message
          : "Could not start the experiment.",
      );
    } finally {
      setSubmitting(false);
    }
  }


  async function handleDownload():
  Promise<void> {
    if (!project) {
      return;
    }

    setError(null);

    try {
      await downloadProject(
        project.job_id,
      );
    } catch (
      downloadError: unknown
    ) {
      setError(
        downloadError instanceof Error
          ? downloadError.message
          : "Download failed.",
      );
    }
  }


  async function handleExport(
    kind: ExportKind,
  ): Promise<void> {
    setError(null);

    try {
      await downloadExport(kind);
    } catch (
      exportError: unknown
    ) {
      setError(
        exportError instanceof Error
          ? exportError.message
          : "Export failed.",
      );
    }
  }


  function renderNavigation() {
    return (
      <header className="app-header">
        <button
          className="brand"
          type="button"
          onClick={() =>
            navigate("build")
          }
        >
          <span className="brand-mark">
            <Sparkles size={18} />
          </span>

          <span>
            <strong>ForgeAgent</strong>
            <small>
              Multi-model coding system
            </small>
          </span>
        </button>

        <nav
          className={
            mobileNavigation
              ? "primary-nav is-open"
              : "primary-nav"
          }
        >
          <button
            className={
              view === "build"
                ? "is-active"
                : ""
            }
            type="button"
            onClick={() =>
              navigate("build")
            }
          >
            <Rocket size={16} />
            Build
          </button>

          <button
            className={
              view === "projects" ||
              view === "workspace"
                ? "is-active"
                : ""
            }
            type="button"
            onClick={() =>
              navigate("projects")
            }
          >
            <FolderGit2 size={16} />
            Projects
          </button>

          <button
            className={
              view === "research"
                ? "is-active"
                : ""
            }
            type="button"
            onClick={() =>
              navigate("research")
            }
          >
            <FlaskConical size={16} />
            Research
          </button>

          <button
            className={
              view === "system"
                ? "is-active"
                : ""
            }
            type="button"
            onClick={() =>
              navigate("system")
            }
          >
            <ServerCog size={16} />
            System
          </button>
        </nav>

        <div className="header-actions">
          <span
            className={
              readiness?.ready
                ? "health-badge is-ready"
                : "health-badge"
            }
          >
            <span />
            {readiness?.ready
              ? "System ready"
              : "Check system"}
          </span>

          <button
            className="mobile-menu"
            type="button"
            aria-label="Toggle navigation"
            onClick={() =>
              setMobileNavigation(
                (open) => !open,
              )
            }
          >
            {mobileNavigation
              ? <X size={20} />
              : <Menu size={20} />}
          </button>
        </div>
      </header>
    );
  }


  function renderError() {
    if (!error) {
      return null;
    }

    return (
      <div className="error-banner">
        <CircleAlert size={18} />
        <span>{error}</span>

        <button
          type="button"
          onClick={() =>
            setError(null)
          }
          aria-label="Dismiss error"
        >
          <X size={17} />
        </button>
      </div>
    );
  }


  function renderBuild() {
    return (
      <main className="build-page">
        <section className="hero">
          <AgentScene
            activeStage="idle"
            completed={false}
            failed={false}
          />

          <div className="hero-glow" />

          <div className="hero-content">
            <div className="eyebrow">
              <span>
                <Sparkles size={13} />
              </span>
              Local agentic development
            </div>

            <h1>
              Describe it.
              <br />
              <span>
                Watch agents build it.
              </span>
            </h1>

            <p>
              Multiple local models analyze,
              generate, test and repair your
              project inside a secure Docker
              environment.
            </p>

            <div className="prompt-composer">
              <div className="composer-topline">
                <div>
                  <Bot size={17} />
                  Project requirement
                </div>

                <span>
                  {prompt.length.toLocaleString()}
                  /20,000
                </span>
              </div>

              <textarea
                value={prompt}
                maxLength={20_000}
                placeholder={
                  "What should the agents build?"
                }
                onChange={(event) =>
                  setPrompt(
                    event.target.value,
                  )
                }
              />

              <div className="composer-footer">
                <button
                  className="example-button"
                  type="button"
                  onClick={() =>
                    setPrompt(
                      SAMPLE_PROMPT,
                    )
                  }
                >
                  <Zap size={14} />
                  Use example
                </button>

                <button
                  className="generate-button"
                  type="button"
                  disabled={
                    submitting ||
                    !prompt.trim()
                  }
                  onClick={() =>
                    void submitProject()
                  }
                >
                  {submitting
                    ? (
                      <>
                        <LoaderCircle
                          className="spin"
                          size={17}
                        />
                        Starting agents
                      </>
                    )
                    : (
                      <>
                        <Play size={16} />
                        Build project
                      </>
                    )}
                </button>
              </div>
            </div>
          </div>
        </section>

        <section className="build-controls">
          <div className="section-heading">
            <div>
              <span className="section-kicker">
                Execution strategy
              </span>

              <h2>
                Choose how agents collaborate
              </h2>
            </div>

            <p>
              Auto routing keeps simple work
              fast and reserves larger teams
              for harder projects.
            </p>
          </div>

          <div className="mode-grid">
            {MODE_OPTIONS.map(
              (mode) => (
                <button
                  key={mode.value}
                  className={
                    requestedMode ===
                    mode.value
                      ? "mode-card is-selected"
                      : "mode-card"
                  }
                  type="button"
                  onClick={() =>
                    setRequestedMode(
                      mode.value,
                    )
                  }
                >
                  <span className="mode-check">
                    {requestedMode ===
                    mode.value
                      ? (
                        <CheckCircle2
                          size={17}
                        />
                      )
                      : <span />}
                  </span>

                  <strong>{mode.label}</strong>
                  <small>{mode.badge}</small>
                  <p>{mode.description}</p>
                </button>
              ),
            )}
          </div>

          {requestedMode === "custom" && (
            <div className="model-picker">
              <div className="model-picker-head">
                <div>
                  <Layers3 size={18} />
                  <span>Select models</span>
                </div>

                <small>
                  {selectedModels.length}/
                  {maximumModels}
                </small>
              </div>

              <div className="model-picker-grid">
                {availableModels.map(
                  (model) => {
                    const selected =
                      selectedModels.includes(
                        model.model_id,
                      );

                    return (
                      <button
                        key={model.model_id}
                        className={
                          selected
                            ? "model-option is-selected"
                            : "model-option"
                        }
                        type="button"
                        disabled={
                          !model.installed
                        }
                        onClick={() =>
                          toggleModel(
                            model.model_id,
                          )
                        }
                      >
                        <span className="model-avatar">
                          {model.provider
                            .slice(0, 1)
                            .toUpperCase()}
                        </span>

                        <span>
                          <strong>
                            {model.display_name}
                          </strong>

                          <small>
                            {model.provider} ·{" "}
                            {model.tier}
                          </small>
                        </span>

                        <span
                          className={
                            model.installed
                              ? "installed-dot"
                              : "installed-dot is-off"
                          }
                        />
                      </button>
                    );
                  },
                )}
              </div>
            </div>
          )}
        </section>

        <section className="recent-strip">
          <div className="section-heading compact">
            <div>
              <span className="section-kicker">
                Continue working
              </span>

              <h2>Recent projects</h2>
            </div>

            <button
              className="text-button"
              type="button"
              onClick={() =>
                navigate("projects")
              }
            >
              View all
              <ChevronRight size={16} />
            </button>
          </div>

          <div className="recent-grid">
            {history.slice(
              0,
              3,
            ).map(
              (historyProject) => (
                <button
                  key={
                    historyProject.job_id
                  }
                  className="recent-card"
                  type="button"
                  onClick={() =>
                    void openProject(
                      historyProject,
                    )
                  }
                >
                  <div className="recent-icon">
                    <Code2 size={19} />
                  </div>

                  <div>
                    <strong>
                      {shortText(
                        historyProject.prompt,
                        64,
                      )}
                    </strong>

                    <span>
                      {statusLabel(
                        historyProject,
                      )}
                      {" · "}
                      {formatDate(
                        historyProject.updated_at,
                      )}
                    </span>
                  </div>

                  <ChevronRight size={17} />
                </button>
              ),
            )}

            {!loadingData &&
              history.length === 0 && (
                <div className="empty-card">
                  <Sparkles size={20} />
                  Your generated projects
                  will appear here.
                </div>
              )}
          </div>
        </section>
      </main>
    );
  }


  function renderProjects() {
    return (
      <main className="content-page">
        <div className="page-title">
          <div>
            <span className="section-kicker">
              Saved locally
            </span>

            <h1>Project history</h1>

            <p>
              Reopen generated code,
              verification output and model
              decisions.
            </p>
          </div>

          <button
            className="primary-button"
            type="button"
            onClick={() =>
              navigate("build")
            }
          >
            <Rocket size={16} />
            New project
          </button>
        </div>

        <div className="project-list">
          {history.map(
            (historyProject) => (
              <button
                key={
                  historyProject.job_id
                }
                className="project-row"
                type="button"
                onClick={() =>
                  void openProject(
                    historyProject,
                  )
                }
              >
                <div className="project-row-icon">
                  <FileCode2 size={20} />
                </div>

                <div className="project-row-main">
                  <strong>
                    {shortText(
                      historyProject.prompt,
                      100,
                    )}
                  </strong>

                  <span>
                    {historyProject
                      .selected_model_name ??
                      "Model pending"}
                    {" · "}
                    {historyProject
                      .execution_mode ??
                      historyProject
                        .requested_execution_mode}
                  </span>
                </div>

                <div
                  className={
                    "status-chip " +
                    `is-${historyProject.status}`
                  }
                >
                  {statusLabel(
                    historyProject,
                  )}
                </div>

                <span className="project-date">
                  {formatDate(
                    historyProject.updated_at,
                  )}
                </span>

                <ChevronRight size={18} />
              </button>
            ),
          )}
        </div>
      </main>
    );
  }


  function renderWorkspace() {
    if (!project) {
      return null;
    }

    const running =
      isRunning(project.status);

    return (
      <main className="workspace">
        <div className="workspace-topbar">
          <button
            className="icon-text-button"
            type="button"
            onClick={() =>
              navigate("projects")
            }
          >
            <ArrowLeft size={17} />
            Projects
          </button>

          <div className="workspace-title">
            <span>
              {shortText(
                project.prompt,
                68,
              )}
            </span>

            <small>
              {project.job_id.slice(
                0,
                8,
              )}
            </small>
          </div>

          <div className="workspace-actions">
            <span
              className={
                "status-chip " +
                `is-${project.status}`
              }
            >
              {running && (
                <LoaderCircle
                  className="spin"
                  size={14}
                />
              )}

              {statusLabel(project)}
            </span>

            <button
              className="secondary-button"
              type="button"
              disabled={
                !project.download_available
              }
              onClick={() =>
                void handleDownload()
              }
            >
              <Download size={16} />
              Download
            </button>

            {!running && project.project_directory && (
              <button
                className="secondary-button"
                type="button"
                onClick={() => void retryVerification()}
              >
                <RefreshCw size={16} />
                Retry verification
              </button>
            )}
          </div>
        </div>

        <section className="workspace-stage">
          <AgentScene
            activeStage={
              project.current_stage
            }
            completed={
              project.status ===
                "completed" &&
              project.success === true
            }
            failed={
              !running &&
              project.success === false
            }
          />

          <div className="stage-content">
            <span>
              {project.current_stage
                .replaceAll("_", " ")}
            </span>

            <h2>
              {project.current_message}
            </h2>

            <div className="stage-meta">
              <span>
                <Bot size={14} />
                {project.execution_mode ??
                  project.requested_execution_mode} mode
              </span>

              <span>
                <Layers3 size={14} />
                {project.participating_models.length > 0
                  ? project.participating_models.join(", ")
                  : "Models pending"}
              </span>

              {running && project.files.length > 0 && (
                <span>
                  <ShieldCheck size={14} />
                  Code ready — tests running
                </span>
              )}

              {!running && project.success && (
                <span>
                  <ShieldCheck size={14} />
                  {project.verification_level ===
                  "static_browser_smoke"
                    ? "Sandboxed Chromium page-load smoke check; no functional tests ran"
                    : project.verification_level ===
                      "automated_tests"
                      ? "Automated pytest suite passed"
                      : "Verified"}
                </span>
              )}
            </div>
          </div>
        </section>

        <div className="workspace-tabs">
          {(
            [
              ["code", "Code", Code2],
              ...(project.preview_available
                ? [["preview", "Preview", Eye] as const]
                : []),
              [
                "overview",
                "Overview",
                Gauge,
              ],
              [
                "activity",
                "Activity",
                Activity,
              ],
              [
                "models",
                "Models",
                Layers3,
              ],
              [
                "tests",
                "Tests",
                Terminal,
              ],
            ] as const
          ).map(
            (
              [
                tab,
                label,
                Icon,
              ],
            ) => (
              <button
                key={tab}
                className={
                  workspaceTab === tab
                    ? "is-active"
                    : ""
                }
                type="button"
                onClick={() => {
                  if (tab === "preview") {
                    void refreshPreview();
                  } else {
                    setWorkspaceTab(tab);
                  }
                }}
              >
                <Icon size={15} />
                {label}
              </button>
            ),
          )}
        </div>

        {workspaceTab === "code" && (
          <section className="code-workspace">
            <aside className="file-explorer">
              <div className="panel-title">
                <FolderGit2 size={16} />
                Files
                <span>
                  {project.files.length}
                </span>
              </div>

              <div className="file-list">
                {project.files.map(
                  (file) => (
                    <button
                      key={file.path}
                      className={
                        selectedFile?.path ===
                        file.path
                          ? "is-active"
                          : ""
                      }
                      type="button"
                      onClick={() =>
                        setSelectedFilePath(
                          file.path,
                        )
                      }
                    >
                      <FileCode2
                        size={15}
                      />

                      <span>{file.path}</span>
                    </button>
                  ),
                )}
              </div>
            </aside>

            <div className="editor-panel">
              <div className="editor-header">
                <span>
                  {selectedFile?.path ??
                    "No generated file"}
                </span>

                <small>
                  {selectedFile?.language ??
                    "plaintext"}
                </small>
              </div>

              <div className="editor-frame">
                <Editor
                  height="100%"
                  theme="vs-dark"
                  language={languageForFile(
                    selectedFile,
                  )}
                  value={
                    selectedFile?.content ??
                    "// Waiting for generated code..."
                  }
                  options={{
                    readOnly: true,
                    minimap: {
                      enabled: false,
                    },
                    fontSize: 14,
                    lineHeight: 22,
                    padding: {
                      top: 16,
                    },
                    smoothScrolling: true,
                    scrollBeyondLastLine:
                      false,
                    automaticLayout: true,
                    wordWrap: "on",
                  }}
                />
              </div>
            </div>
          </section>
        )}

        {workspaceTab === "preview" && (
          <section className="website-preview">
            <div className="preview-toolbar">
              <div>
                <strong>
                  <Eye size={16} />
                  Website preview
                </strong>
                <small>
                  Visual preview only. This does not test website behavior
                  or change the verification result.
                </small>
              </div>

              <button
                className="secondary-button"
                type="button"
                disabled={
                  !project.preview_available ||
                  previewState === "loading"
                }
                onClick={() => void refreshPreview()}
              >
                {previewState === "loading"
                  ? <LoaderCircle className="spin" size={15} />
                  : <RefreshCw size={15} />}
                Refresh Preview
              </button>
            </div>

            {!project.preview_available ? (
              <div className="preview-message" role="status">
                <CircleAlert size={20} />
                <span>
                  Preview unavailable: this project has no supported
                  static website entry point.
                </span>
              </div>
            ) : previewState === "error" ? (
              <div className="preview-message is-error" role="alert">
                <CircleAlert size={20} />
                <span>
                  Preview could not be loaded: {previewError}
                </span>
              </div>
            ) : previewState === "idle" ? (
              <div className="preview-message" role="status">
                <Eye size={20} />
                <span>
                  Select Refresh Preview to load the generated site.
                </span>
              </div>
            ) : (
              <>
                {previewState === "loading" && (
                  <div className="preview-message" role="status">
                    <LoaderCircle className="spin" size={20} />
                    <span>Loading website preview…</span>
                  </div>
                )}
                <iframe
                  key={previewRevision}
                  className="preview-frame"
                  title="Generated website preview"
                  src={getProjectPreviewUrl(project.job_id)}
                  sandbox="allow-scripts"
                  referrerPolicy="no-referrer"
                  onLoad={() => setPreviewState("ready")}
                  onError={() => {
                    setPreviewState("error");
                    setPreviewError(
                      "The browser could not display the preview.",
                    );
                  }}
                />
              </>
            )}
          </section>
        )}

        {workspaceTab ===
          "overview" && (
          <section className="overview-grid">
            <article className="metric-card">
              <Gauge size={19} />
              <span>Quality score</span>

              <strong>
                {quality
                  ? `${quality.score}/100`
                  : "Pending"}
              </strong>

              <small>
                {quality?.grade
                  ? `Grade ${quality.grade}`
                  : "Run completes first"}
              </small>
            </article>

            <article className="metric-card">
              <Bot size={19} />
              <span>Selected model</span>

              <strong>
                {project
                  .selected_model_name ??
                  "Routing"}
              </strong>

              <small>
                {project.execution_mode ??
                  "Pending mode"}
              </small>
            </article>

            <article className="metric-card">
              <ShieldCheck size={19} />
              <span>Repair attempts</span>

              <strong>
                {project.debugger_attempts +
                  project
                    .test_repair_attempts}
              </strong>

              <small>
                Source and test repairs
              </small>
            </article>

            <article className="metric-card">
              <FileCode2 size={19} />
              <span>Generated files</span>

              <strong>
                {project.files.length}
              </strong>

              <small>
                Ready to download
              </small>
            </article>

            <article className="overview-panel">
              <div className="panel-title">
                <Sparkles size={16} />
                Routing decision
              </div>

              <p>
                {project.routing_reason ??
                  "The router is analyzing the requirement."}
              </p>

              {project.selection_reason && (
                <p>
                  <strong>
                    Candidate selection:
                  </strong>{" "}
                  {project.selection_reason}
                </p>
              )}
            </article>

            <article className="overview-panel">
              <div className="panel-title">
                <FileCode2 size={16} />
                Documentation
              </div>

              <p>
                {documentation
                  ? (
                    `${documentation.project_title} · ` +
                    `${documentation.file_count} files · ` +
                    documentation.languages.join(
                      ", ",
                    )
                  )
                  : (
                    "Documentation becomes available " +
                    "after generation."
                  )}
              </p>

              <button
                className="secondary-button"
                type="button"
                disabled={!documentation}
                onClick={() => {
                  if (project) {
                    void downloadProjectDocumentation(
                      project.job_id,
                    );
                  }
                }}
              >
                <Download size={15} />
                Download README
              </button>
            </article>
          </section>
        )}

        {workspaceTab ===
          "activity" && (
          <section className="activity-panel">
            {project.events.map(
              (
                event,
                index,
              ) => (
                <div
                  className="activity-row"
                  key={
                    `${event.stage}-${index}`
                  }
                >
                  <span
                    className={
                      index ===
                      project.events.length -
                        1
                        ? "activity-dot is-current"
                        : "activity-dot"
                    }
                  />

                  <div>
                    <strong>
                      {event.stage.replaceAll(
                        "_",
                        " ",
                      )}
                    </strong>

                    <p>{event.message}</p>
                  </div>
                </div>
              ),
            )}
          </section>
        )}

        {workspaceTab ===
          "models" && (
          <section className="candidate-grid">
            {project.model_candidates.map(
              (candidate) => (
                <article
                  className={
                    candidate.success
                      ? "candidate-card is-valid"
                      : "candidate-card is-invalid"
                  }
                  key={candidate.model_id}
                >
                  <div className="candidate-head">
                    <span className="model-avatar">
                      {candidate.provider
                        .slice(0, 1)
                        .toUpperCase()}
                    </span>

                    <div>
                      <strong>
                        {candidate.display_name}
                      </strong>

                      <small>
                        {candidate.provider}
                      </small>
                    </div>

                    {candidate.success
                      ? (
                        <CheckCircle2
                          size={18}
                        />
                      )
                      : (
                        <CircleAlert
                          size={18}
                        />
                      )}
                  </div>

                  <div className="candidate-stats">
                    <span>
                      Score
                      <strong>
                        {candidate.validation_score}
                      </strong>
                    </span>

                    <span>
                      Duration
                      <strong>
                        {candidate.duration_seconds}s
                      </strong>
                    </span>
                  </div>

                  {candidate
                    .validation_issues
                    .map((issue) => (
                      <p key={issue}>
                        {issue}
                      </p>
                    ))}

                  {candidate.error && (
                    <p>{candidate.error}</p>
                  )}

                  {candidate.recovery_attempts > 0 && (
                    <p>
                      Recovered in {candidate.recovery_attempts} attempt(s)
                      {candidate.recovery_model_id
                        ? ` with ${candidate.recovery_model_id}`
                        : ""}.
                    </p>
                  )}

                  {candidate.failure_type && (
                    <small>
                      Failure category: {candidate.failure_type}
                    </small>
                  )}
                </article>
              ),
            )}
          </section>
        )}

        {workspaceTab === "tests" && (
          <section className="terminal-panel">
            <div className="terminal-head">
              <Terminal size={16} />
              {project.verification_level ===
              "static_browser_smoke"
                ? "Browser smoke output"
                : project.original_execution_stdout ||
                    project.original_execution_stderr
                  ? "Original Docker test output"
                  : "Docker test output"}
            </div>

            <pre>
              {project.original_execution_stdout ||
                project.original_execution_stderr ||
                project.execution_stdout ||
                project.execution_stderr ||
                "Waiting for test execution..."}
            </pre>

            {(project.execution_stdout ||
              project.execution_stderr) &&
              (project.execution_stdout !==
                project.original_execution_stdout ||
                project.execution_stderr !==
                  project.original_execution_stderr) && (
                <>
                  <div className="terminal-head">
                    <Terminal size={16} />
                    {project.verification_level ===
                    "static_browser_smoke"
                      ? "Most recent browser smoke output"
                      : "Most recent Docker output"}
                  </div>
                  <pre>
                    {project.execution_stdout ||
                      project.execution_stderr}
                  </pre>
                </>
              )}
          </section>
        )}
      </main>
    );
  }


  function renderResearch() {
    return (
      <main className="content-page">
        <div className="page-title">
          <div>
            <span className="section-kicker">
              Evidence, not assumptions
            </span>

            <h1>Research dashboard</h1>

            <p>
              Evaluate routing, reliability,
              repair behavior and model
              performance using stored runs.
            </p>
          </div>

          <div className="export-actions">
            <button
              type="button"
              onClick={() =>
                void handleExport(
                  "experiments",
                )
              }
            >
              <Download size={15} />
              Experiments CSV
            </button>

            <button
              type="button"
              onClick={() =>
                void handleExport(
                  "research",
                )
              }
            >
              <Download size={15} />
              Research JSON
            </button>
          </div>
        </div>

        <section className="research-metrics">
          <article>
            <span>Total projects</span>

            <strong>
              {analytics?.total_projects ??
                0}
            </strong>
          </article>

          <article>
            <span>Automated test pass rate</span>

            <strong>
              {analytics
                ?.verified_test_pass_rate_percent ??
                0}
              %
            </strong>
          </article>

          <article>
            <span>Self-correction</span>

            <strong>
              {analytics
                ?.self_correction_success_rate_percent ??
                0}
              %
            </strong>
          </article>

          <article>
            <span>Experiments</span>

            <strong>
              {experiments.length}
            </strong>
          </article>
        </section>

        <section className="experiment-layout">
          <article className="experiment-builder">
            <div className="panel-title">
              <Beaker size={17} />
              New controlled experiment
            </div>

            <label>
              Requirement

              <textarea
                value={
                  experimentPrompt
                }
                onChange={(event) =>
                  setExperimentPrompt(
                    event.target.value,
                  )
                }
              />
            </label>

            <div className="form-row">
              <label>
                Baseline model

                <select
                  value={
                    experimentBaseline
                  }
                  onChange={(event) =>
                    setExperimentBaseline(
                      event.target.value,
                    )
                  }
                >
                  {availableModels
                    .filter(
                      (model) =>
                        model.installed,
                    )
                    .map((model) => (
                      <option
                        key={
                          model.model_id
                        }
                        value={
                          model.model_id
                        }
                      >
                        {model.display_name}
                      </option>
                    ))}
                </select>
              </label>

              <label>
                Proposed mode

                <select
                  value={
                    experimentMode
                  }
                  onChange={(event) =>
                    setExperimentMode(
                      event.target
                        .value as
                        | "auto"
                        | "quick"
                        | "balanced"
                        | "full",
                    )
                  }
                >
                  <option value="auto">
                    Auto
                  </option>

                  <option value="quick">
                    Quick
                  </option>

                  <option value="balanced">
                    Balanced
                  </option>

                  <option value="full">
                    Full
                  </option>
                </select>
              </label>
            </div>

            <button
              className="primary-button"
              type="button"
              disabled={submitting}
              onClick={() =>
                void startExperiment()
              }
            >
              <FlaskConical size={16} />
              Run comparison
            </button>
          </article>

          <article className="experiment-status">
            <div className="panel-title">
              <Activity size={17} />
              Current experiment
            </div>

            {activeExperiment
              ? (
                <>
                  <div
                    className={
                      "status-chip " +
                      `is-${activeExperiment.status}`
                    }
                  >
                    {activeExperiment.status}
                  </div>

                  <h3>
                    {activeExperiment
                      .current_stage
                      .replaceAll(
                        "_",
                        " ",
                      )}
                  </h3>

                  <p>
                    {activeExperiment
                      .current_message}
                  </p>

                  {activeExperiment
                    .comparison && (
                    <div className="comparison-result">
                      <span>Winner</span>

                      <strong>
                        {activeExperiment
                          .comparison
                          .winner}
                      </strong>

                      <p>
                        {activeExperiment
                          .comparison
                          .conclusion}
                      </p>
                    </div>
                  )}
                </>
              )
              : (
                <div className="empty-state">
                  <Beaker size={24} />
                  Start a baseline-versus-router
                  experiment.
                </div>
              )}
          </article>
        </section>

        <section className="model-table-panel">
          <div className="panel-title">
            <Gauge size={17} />
            Model performance
          </div>

          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Selected</th>
                  <th>Project success</th>
                  <th>Candidate runs</th>
                  <th>Validity</th>
                  <th>Average score</th>
                </tr>
              </thead>

              <tbody>
                {analytics
                  ?.model_performance
                  .map((model) => (
                    <tr
                      key={
                        model.model_id
                      }
                    >
                      <td>
                        <strong>
                          {model.display_name}
                        </strong>

                        <small>
                          {model.model_id}
                        </small>
                      </td>

                      <td>
                        {model.selected_projects}
                      </td>

                      <td>
                        {model.selected_success_rate}%
                      </td>

                      <td>
                        {model.candidate_runs}
                      </td>

                      <td>
                        {model.candidate_validity_rate}%
                      </td>

                      <td>
                        {model.average_validation_score}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    );
  }


  function renderSystem() {
    return (
      <main className="content-page">
        <div className="page-title">
          <div>
            <span className="section-kicker">
              Local infrastructure
            </span>

            <h1>System readiness</h1>

            <p>
              Verify every dependency before
              starting a long generation run.
            </p>
          </div>

          <button
            className="secondary-button"
            type="button"
            onClick={() =>
              void refreshReadiness()
            }
          >
            <RefreshCw size={16} />
            Run checks
          </button>
        </div>

        <section className="system-summary">
          <div
            className={
              readiness?.ready
                ? "system-orb is-ready"
                : "system-orb"
            }
          >
            {readiness?.ready
              ? (
                <CheckCircle2
                  size={34}
                />
              )
              : (
                <CircleAlert
                  size={34}
                />
              )}
          </div>

          <div>
            <span>
              {readiness?.ready
                ? "All systems operational"
                : "System needs attention"}
            </span>

            <p>
              {readiness
                ? (
                  `${readiness.installed_model_count} ` +
                  "models installed · " +
                  `${readiness.error_count} errors · ` +
                  `${readiness.warning_count} warnings`
                )
                : "Readiness data is loading."}
            </p>
          </div>
        </section>

        <section className="readiness-grid">
          {readiness?.checks.map(
            (check) => (
              <article
                key={check.name}
                className={
                  "readiness-card " +
                  `is-${check.status}`
                }
              >
                <div>
                  {check.status === "ready"
                    ? (
                      <CheckCircle2
                        size={19}
                      />
                    )
                    : (
                      <CircleAlert
                        size={19}
                      />
                    )}

                  <strong>
                    {check.name.replaceAll(
                      "_",
                      " ",
                    )}
                  </strong>
                </div>

                <p>{check.message}</p>

                <span>
                  {check.required
                    ? "Required"
                    : "Optional"}
                </span>
              </article>
            ),
          )}
        </section>
      </main>
    );
  }


  return (
    <div className="app-shell">
      {renderNavigation()}
      {renderError()}

      {view === "build" &&
        renderBuild()}

      {view === "projects" &&
        renderProjects()}

      {view === "workspace" &&
        renderWorkspace()}

      {view === "research" &&
        renderResearch()}

      {view === "system" &&
        renderSystem()}
    </div>
  );
}


export default App;
