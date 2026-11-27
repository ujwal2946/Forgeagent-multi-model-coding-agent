let audioContext: AudioContext | null =
  null;

let originalDocumentTitle =
  document.title || "ForgeAgent";

let titleRestoreTimer:
  number | null = null;

type WebkitWindow = Window & {
  webkitAudioContext?:
    typeof AudioContext;
};

type ProjectNotification = {
  jobId: string;
  success: boolean;
  outcome?: string;
  selectedModel?: string | null;
  error?: string | null;
};

const notifiedJobs =
  new Set<string>();


function getAudioContext():
AudioContext | null {
  if (audioContext) {
    return audioContext;
  }

  const AudioContextClass =
    window.AudioContext ??
    (
      window as WebkitWindow
    ).webkitAudioContext;

  if (!AudioContextClass) {
    return null;
  }

  try {
    audioContext =
      new AudioContextClass();

    return audioContext;
  } catch {
    return null;
  }
}


function updateDocumentTitle(
  title: string,
): void {
  if (titleRestoreTimer !== null) {
    window.clearTimeout(
      titleRestoreTimer,
    );
  }

  document.title = title;

  titleRestoreTimer =
    window.setTimeout(
      () => {
        document.title =
          originalDocumentTitle;

        titleRestoreTimer = null;
      },
      30_000,
    );
}


function injectToastAnimation():
void {
  if (
    document.getElementById(
      "forge-agent-toast-styles",
    )
  ) {
    return;
  }

  const style =
    document.createElement("style");

  style.id =
    "forge-agent-toast-styles";

  style.textContent = `
    @keyframes forgeToastEnter {
      from {
        opacity: 0;
        transform:
          translate3d(0, 22px, 0)
          scale(0.96);
      }

      to {
        opacity: 1;
        transform:
          translate3d(0, 0, 0)
          scale(1);
      }
    }

    @keyframes forgeToastLeave {
      from {
        opacity: 1;
        transform:
          translate3d(0, 0, 0)
          scale(1);
      }

      to {
        opacity: 0;
        transform:
          translate3d(0, 18px, 0)
          scale(0.97);
      }
    }

    .forge-agent-result-toast {
      animation:
        forgeToastEnter
        260ms
        cubic-bezier(
          0.22,
          1,
          0.36,
          1
        )
        forwards;
    }

    .forge-agent-result-toast.is-leaving {
      animation:
        forgeToastLeave
        220ms
        ease
        forwards;
    }
  `;

  document.head.appendChild(
    style,
  );
}


function removeExistingToast():
void {
  const existing =
    document.getElementById(
      "forge-agent-result-toast",
    );

  if (existing) {
    existing.remove();
  }
}


function showToast(
  success: boolean,
  title: string,
  message: string,
): void {
  injectToastAnimation();
  removeExistingToast();

  const toast =
    document.createElement("div");

  toast.id =
    "forge-agent-result-toast";

  toast.className =
    "forge-agent-result-toast";

  toast.setAttribute(
    "role",
    success ? "status" : "alert",
  );

  toast.setAttribute(
    "aria-live",
    success
      ? "polite"
      : "assertive",
  );

  Object.assign(
    toast.style,
    {
      position: "fixed",
      right: "24px",
      bottom: "24px",
      zIndex: "99999",
      display: "grid",
      gridTemplateColumns:
        "44px minmax(0, 1fr) 32px",
      alignItems: "start",
      gap: "12px",
      width:
        "min(420px, calc(100vw - 32px))",
      padding: "16px",
      borderRadius: "18px",
      color: "#f8fafc",
      background: success
        ? (
            "linear-gradient(" +
            "135deg, " +
            "rgba(7, 45, 38, 0.98), " +
            "rgba(10, 25, 35, 0.98)" +
            ")"
          )
        : (
            "linear-gradient(" +
            "135deg, " +
            "rgba(65, 18, 27, 0.98), " +
            "rgba(24, 17, 30, 0.98)" +
            ")"
          ),
      border: success
        ? (
            "1px solid " +
            "rgba(52, 211, 153, 0.42)"
          )
        : (
            "1px solid " +
            "rgba(251, 113, 133, 0.48)"
          ),
      boxShadow:
        "0 24px 70px " +
        "rgba(2, 6, 23, 0.48)",
      backdropFilter:
        "blur(20px)",
      WebkitBackdropFilter:
        "blur(20px)",
      fontFamily:
        "Inter, ui-sans-serif, " +
        "system-ui, sans-serif",
    },
  );

  const icon =
    document.createElement("div");

  icon.textContent =
    success ? "✓" : "!";

  Object.assign(
    icon.style,
    {
      display: "grid",
      placeItems: "center",
      width: "44px",
      height: "44px",
      borderRadius: "14px",
      fontSize: "22px",
      fontWeight: "800",
      color: success
        ? "#6ee7b7"
        : "#fda4af",
      background: success
        ? "rgba(16, 185, 129, 0.16)"
        : "rgba(244, 63, 94, 0.16)",
      border: success
        ? (
            "1px solid " +
            "rgba(52, 211, 153, 0.32)"
          )
        : (
            "1px solid " +
            "rgba(251, 113, 133, 0.34)"
          ),
    },
  );

  const content =
    document.createElement("div");

  content.style.minWidth = "0";

  const heading =
    document.createElement("strong");

  heading.textContent = title;

  Object.assign(
    heading.style,
    {
      display: "block",
      marginBottom: "5px",
      fontSize: "14px",
      lineHeight: "1.35",
      letterSpacing: "0.01em",
    },
  );

  const description =
    document.createElement("p");

  description.textContent = message;

  Object.assign(
    description.style,
    {
      margin: "0",
      color: "#cbd5e1",
      fontSize: "13px",
      lineHeight: "1.55",
      overflowWrap: "anywhere",
    },
  );

  content.append(
    heading,
    description,
  );

  const closeButton =
    document.createElement("button");

  closeButton.type = "button";
  closeButton.textContent = "×";

  closeButton.setAttribute(
    "aria-label",
    "Close notification",
  );

  Object.assign(
    closeButton.style,
    {
      width: "32px",
      height: "32px",
      padding: "0",
      border: "0",
      borderRadius: "10px",
      color: "#94a3b8",
      background:
        "rgba(148, 163, 184, 0.08)",
      cursor: "pointer",
      fontSize: "21px",
      lineHeight: "1",
    },
  );

  let removed = false;

  const removeToast = (): void => {
    if (removed) {
      return;
    }

    removed = true;

    toast.classList.add(
      "is-leaving",
    );

    window.setTimeout(
      () => {
        toast.remove();
      },
      230,
    );
  };

  closeButton.addEventListener(
    "click",
    removeToast,
  );

  toast.append(
    icon,
    content,
    closeButton,
  );

  document.body.appendChild(
    toast,
  );

  window.setTimeout(
    removeToast,
    success ? 8_000 : 12_000,
  );
}


export function prepareNotifications():
void {
  originalDocumentTitle =
    document.title || "ForgeAgent";

  const context =
    getAudioContext();

  if (
    context &&
    context.state === "suspended"
  ) {
    void context.resume();
  }

  if (
    "Notification" in window &&
    Notification.permission ===
      "default"
  ) {
    void Notification
      .requestPermission()
      .catch(() => {
        // In-app notification and sound
        // still work when permission fails.
      });
  }
}


function playTone(
  frequency: number,
  startTime: number,
  duration: number,
  volume = 0.16,
): void {
  const context =
    getAudioContext();

  if (!context) {
    return;
  }

  const oscillator =
    context.createOscillator();

  const gain =
    context.createGain();

  oscillator.type = "sine";

  oscillator.frequency.setValueAtTime(
    frequency,
    startTime,
  );

  gain.gain.setValueAtTime(
    0.0001,
    startTime,
  );

  gain.gain.exponentialRampToValueAtTime(
    volume,
    startTime + 0.02,
  );

  gain.gain.exponentialRampToValueAtTime(
    0.0001,
    startTime + duration,
  );

  oscillator.connect(gain);
  gain.connect(
    context.destination,
  );

  oscillator.start(startTime);

  oscillator.stop(
    startTime + duration,
  );
}


function playSuccessSound():
void {
  const context =
    getAudioContext();

  if (!context) {
    return;
  }

  const play = (): void => {
    const start =
      context.currentTime + 0.04;

    playTone(
      523.25,
      start,
      0.15,
    );

    playTone(
      659.25,
      start + 0.16,
      0.15,
    );

    playTone(
      783.99,
      start + 0.32,
      0.28,
      0.2,
    );
  };

  if (
    context.state === "suspended"
  ) {
    void context
      .resume()
      .then(play)
      .catch(() => {
        // The visible toast remains available.
      });

    return;
  }

  play();
}


function playFailureSound():
void {
  const context =
    getAudioContext();

  if (!context) {
    return;
  }

  const play = (): void => {
    const start =
      context.currentTime + 0.04;

    playTone(
      392,
      start,
      0.2,
    );

    playTone(
      293.66,
      start + 0.21,
      0.32,
      0.19,
    );
  };

  if (
    context.state === "suspended"
  ) {
    void context
      .resume()
      .then(play)
      .catch(() => {
        // The visible toast remains available.
      });

    return;
  }

  play();
}


function showSystemNotification(
  title: string,
  message: string,
): void {
  if (
    !("Notification" in window)
  ) {
    return;
  }

  if (
    Notification.permission !==
      "granted"
  ) {
    return;
  }

  try {
    const notification =
      new Notification(
        title,
        {
          body: message,
          icon: "/vite.svg",
          tag:
            "forge-agent-result",
          requireInteraction: false,
          silent: true,
        },
      );

    notification.onclick =
      () => {
        window.focus();

        notification.close();
      };
  } catch {
    // The visible toast remains available.
  }
}


export function notifyProjectFinished(
  project: ProjectNotification,
): void {
  if (
    notifiedJobs.has(
      project.jobId,
    )
  ) {
    return;
  }

  notifiedJobs.add(
    project.jobId,
  );

  if (project.success) {
    const title =
      "Project completed successfully";

    const message =
      project.selectedModel
        ? (
            "Generated and verified using " +
            `${project.selectedModel}.`
          )
        : (
            "Your project was generated, " +
            "tested and verified."
          );

    playSuccessSound();

    showToast(
      true,
      title,
      message,
    );

    showSystemNotification(
      "ForgeAgent completed",
      message,
    );

    updateDocumentTitle(
      "✓ Project Ready | ForgeAgent",
    );

    return;
  }

  const title =
    project.outcome === "verification_failed"
      ? "Verification failed"
      : project.outcome === "interrupted"
        ? "Project interrupted"
        : project.outcome === "execution_unsupported"
          ? "Execution unsupported"
          : "Project generation failed";

  const message =
    project.error ||
    (
      "Project generation did not " +
      "complete successfully."
    );

  playFailureSound();

  showToast(
    false,
    title,
    message,
  );

  showSystemNotification(
    "ForgeAgent needs attention",
    message,
  );

  updateDocumentTitle(
    "✕ Generation Failed | ForgeAgent",
  );
}
