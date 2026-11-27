import {
  useState,
} from "react";

import Editor from "@monaco-editor/react";

import {
  CheckCircle2,
  CircleAlert,
  Clock3,
  Code2,
  Cpu,
  Crown,
  LoaderCircle,
  XCircle,
} from "lucide-react";

import type {
  GeneratedFile,
  ProjectStatus,
} from "../types";

import "./ModelEnsemble.css";


interface ModelEnsembleProps {
  project: ProjectStatus;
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
      text: "plaintext",
    };

  return (
    aliases[
      file.language.toLowerCase()
    ] ??
    file.language ??
    "plaintext"
  );
}


function ModelEnsemble({
  project,
}: ModelEnsembleProps) {
  const candidates =
    project.model_candidates;

  const [
    selectedModelId,
    setSelectedModelId,
  ] = useState<string | null>(
    null,
  );

  const [
    selectedFilePath,
    setSelectedFilePath,
  ] = useState<string | null>(
    null,
  );

  const selectedCandidate =
    candidates.find(
      (candidate) =>
        candidate.model_id ===
        selectedModelId,
    ) ??
    candidates.find(
      (candidate) =>
        candidate.model_id ===
        project.selected_model,
    ) ??
    candidates[0];

  const selectedFile =
    selectedCandidate
      ?.files.find(
        (file) =>
          file.path ===
          selectedFilePath,
      ) ??
    selectedCandidate
      ?.files[0];

  if (candidates.length === 0) {
    const generationRunning =
      project.status === "running";

    return (
      <section
        className={
          "ensemble-section " +
          "ensemble-empty"
        }
      >
        {generationRunning ? (
          <LoaderCircle
            className="spin"
            size={28}
          />
        ) : (
          <Cpu size={28} />
        )}

        <h2>
          {generationRunning
            ? (
                "Models are generating " +
                "candidates"
              )
            : "No candidates available"}
        </h2>

        <p>
          {project.current_message}
        </p>
      </section>
    );
  }

  return (
    <section className="ensemble-section">
      <div className="ensemble-heading">
        <div>
          <span className="ensemble-kicker">
            CANDIDATE COMPARISON
          </span>

          <h2>
            Compare every model before
            the winner is selected.
          </h2>
        </div>

        <div className="ensemble-count">
          <Cpu size={15} />

          {candidates.length} models
        </div>
      </div>

      <div className="model-grid">
        {candidates.map(
          (candidate) => {
            const isWinner =
              candidate.model_id ===
              project.selected_model;

            const isActive =
              candidate.model_id ===
              selectedCandidate
                ?.model_id;

            const cardClasses = [
              "model-card",
              isWinner
                ? "model-card-selected"
                : "",
              isActive
                ? "model-card-active"
                : "",
              !candidate.success
                ? "model-card-failed"
                : "",
            ]
              .filter(Boolean)
              .join(" ");

            return (
              <button
                type="button"
                className={
                  cardClasses
                }
                key={
                  candidate.model_id
                }
                onClick={() => {
                  setSelectedModelId(
                    candidate.model_id,
                  );

                  setSelectedFilePath(
                    candidate
                      .files[0]
                      ?.path ?? null,
                  );
                }}
              >
                {isWinner && (
                  <span className="winner-badge">
                    <Crown size={12} />
                    Winner
                  </span>
                )}

                <span className="model-card-top">
                  <span className="provider-logo">
                    {candidate
                      .provider
                      .slice(0, 1)
                      .toUpperCase()}
                  </span>

                  <span className="model-identity">
                    <strong>
                      {
                        candidate
                          .display_name
                      }
                    </strong>

                    <small>
                      {candidate.provider}
                    </small>
                  </span>

                  <span className="candidate-state">
                    {candidate.success ? (
                      <CheckCircle2
                        size={17}
                      />
                    ) : (
                      <XCircle
                        size={17}
                      />
                    )}
                  </span>
                </span>

                <span className="model-role">
                  {candidate.role}
                </span>

                <span className="model-metadata">
                  <span>
                    <small>SCORE</small>

                    <strong>
                      {
                        candidate
                          .validation_score
                      }
                    </strong>
                  </span>

                  <span>
                    <small>TIME</small>

                    <strong>
                      {
                        candidate
                          .duration_seconds
                      }
                      s
                    </strong>
                  </span>

                  <span>
                    <small>FILES</small>

                    <strong>
                      {
                        candidate
                          .files.length
                      }
                    </strong>
                  </span>
                </span>
              </button>
            );
          },
        )}
      </div>

      {project.selection_reason && (
        <div className="selection-reason">
          <Crown size={17} />

          <div>
            <strong>
              Why this candidate won
            </strong>

            <p>
              {project.selection_reason}
            </p>
          </div>
        </div>
      )}

      {selectedCandidate && (
        <div className="candidate-inspector">
          <header className="candidate-inspector-header">
            <div>
              <span>
                SELECTED FOR INSPECTION
              </span>

              <h3>
                {
                  selectedCandidate
                    .display_name
                }
              </h3>
            </div>

            <div
              className={
                selectedCandidate
                  .success
                  ? "candidate-success"
                  : "candidate-failure"
              }
            >
              {selectedCandidate
                .success ? (
                <CheckCircle2
                  size={15}
                />
              ) : (
                <CircleAlert
                  size={15}
                />
              )}

              {selectedCandidate
                .success
                ? "Valid candidate"
                : "Candidate failed"}
            </div>
          </header>

          {selectedCandidate.error && (
            <div className="candidate-error">
              <CircleAlert
                size={15}
              />

              {selectedCandidate.error}
            </div>
          )}

          {selectedCandidate
            .validation_issues
            .length > 0 && (
            <details className="candidate-issues">
              <summary>
                <CircleAlert
                  size={14}
                />

                {
                  selectedCandidate
                    .validation_issues
                    .length
                }{" "}
                validation issue(s)
              </summary>

              <ul>
                {selectedCandidate
                  .validation_issues
                  .map(
                    (
                      issue,
                      index,
                    ) => (
                      <li
                        key={
                          selectedCandidate
                            .model_id +
                          "-" +
                          index
                        }
                      >
                        {issue}
                      </li>
                    ),
                  )}
              </ul>
            </details>
          )}

          {selectedCandidate
            .files.length > 0 ? (
            <div className="candidate-code-layout">
              <aside className="candidate-files">
                <div className="candidate-files-title">
                  <Code2 size={14} />
                  Files
                </div>

                {selectedCandidate
                  .files
                  .map((file) => (
                    <button
                      type="button"
                      className={
                        file.path ===
                        selectedFile?.path
                          ? "active"
                          : ""
                      }
                      key={file.path}
                      onClick={() => {
                        setSelectedFilePath(
                          file.path,
                        );
                      }}
                    >
                      {file.path}
                    </button>
                  ))}
              </aside>

              <div className="candidate-code">
                <div className="candidate-code-title">
                  <span>
                    {selectedFile
                      ?.path ??
                      "No file selected"}
                  </span>

                  <small>
                    {languageForFile(
                      selectedFile,
                    )}
                  </small>
                </div>

                <Editor
                  height="520px"
                  theme="vs-dark"
                  language={
                    languageForFile(
                      selectedFile,
                    )
                  }
                  value={
                    selectedFile
                      ?.content ?? ""
                  }
                  options={{
                    readOnly: true,
                    minimap: {
                      enabled: false,
                    },
                    automaticLayout:
                      true,
                    scrollBeyondLastLine:
                      false,
                    fontSize: 13,
                    lineHeight: 22,
                    wordWrap: "on",
                  }}
                />
              </div>
            </div>
          ) : (
            <div className="candidate-no-code">
              <Clock3 size={20} />

              No source files were
              returned by this candidate.
            </div>
          )}
        </div>
      )}
    </section>
  );
}


export default ModelEnsemble;