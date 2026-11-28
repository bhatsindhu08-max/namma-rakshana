import { useCallback, useEffect, useRef, useState } from "react";

type Notification = {
  id: string;
  incident_id: string;
  status: "preparing" | "ready" | "answered" | "declined" | "ended" | "completed" | "failed";
  message_text: string | null;
  spoken_text: string | null;
  message_provider: string | null;
  tts_mode: string | null;
  error: string | null;
  category: string;
  ai_summary: string;
  location: string;
  reported_at: string;
  audio_url: string | null;
};

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "/api/v1").replace(/\/$/, "");

function speakMessage(text: string, onEnd: () => void) {
  if (!("speechSynthesis" in window)) return false;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "en-IN";
  utterance.rate = 0.92;
  utterance.onend = onEnd;
  window.speechSynthesis.speak(utterance);
  return true;
}

export default function RecipientCall() {
  const [notification, setNotification] = useState<Notification | null>(null);
  const [phase, setPhase] = useState<"waiting" | "incoming" | "answered" | "finished" | "error">("waiting");
  const [message, setMessage] = useState("Keep this page open. It will ring here when a report is submitted.");
  const [apiError, setApiError] = useState("");
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const answeredRef = useRef(false);
  const dismissedIdsRef = useRef(new Set<string>());

  const updateStatus = useCallback(async (id: string, status: string) => {
    const response = await fetch(`${API_BASE}/notifications/${encodeURIComponent(id)}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Status update failed (${response.status})`);
    setNotification(data as Notification);
  }, []);

  const completeCall = useCallback(async (id: string) => {
    try {
      await updateStatus(id, "completed");
      setPhase("finished");
      setMessage("The voice notification has finished.");
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Could not save the call status.");
    }
  }, [updateStatus]);

  const beginPlayback = useCallback((item: Notification) => {
    audioRef.current?.pause();
    audioRef.current = null;
    window.speechSynthesis?.cancel();
    const onEnd = () => void completeCall(item.id);
    if (item.audio_url) {
      const audio = new Audio(item.audio_url);
      audioRef.current = audio;
      audio.onended = onEnd;
      audio.onerror = () => {
        if (answeredRef.current && speakMessage(item.message_text || "Incident notification.", onEnd)) {
          setMessage("Using browser speech because the saved audio could not be played.");
        } else {
          setApiError("Audio could not play and this browser has no speech fallback. Try Replay or use a current browser.");
        }
      };
      void audio.play().catch(() => {
        if (answeredRef.current && speakMessage(item.message_text || "Incident notification.", onEnd)) {
          setMessage("Using browser speech because the saved audio could not be played.");
        }
      });
      return;
    }
    if (!speakMessage(item.message_text || "Incident notification.", onEnd)) {
      setApiError("This browser does not support speech playback. Try Chrome, Safari, or Edge.");
    }
  }, [completeCall]);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch(`${API_BASE}/notifications/incoming`, { cache: "no-store" });
      if (!response.ok) throw new Error(`Could not check for calls (${response.status})`);
      const items = await response.json() as Notification[];
      const available = items.filter((item) => !dismissedIdsRef.current.has(item.id));
      const active = available.find((item) => item.status === "answered") || available.find((item) => item.status === "ready") || available.find((item) => item.status === "failed");
      if (active) {
        if (active.status === "answered") answeredRef.current = true;
        setNotification((current) => {
          if (current?.id === active.id && current.status === "answered") return current;
          if (current && ["answered", "declined", "ended", "completed"].includes(current.status)) return current;
          return active;
        });
        setPhase((current) => current === "waiting" || current === "incoming" ? (active.status === "ready" ? "incoming" : active.status === "failed" ? "error" : "answered") : current);
        if (active.status === "ready") setMessage("An incident notification is ready. Answer when you are ready to hear it.");
        else if (active.status === "failed") setMessage(active.error || "The voice message could not be prepared. The incident itself remains saved for human review.");
        else setMessage("This call was answered in another session. Press Replay to hear it here.");
        setApiError("");
      }
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "The backend cannot be reached.");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") void refresh();
    };
    document.addEventListener("visibilitychange", refreshWhenVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
      audioRef.current?.pause();
      window.speechSynthesis?.cancel();
    };
  }, [refresh]);

  async function answer() {
    if (!notification || notification.status !== "ready") return;
    answeredRef.current = true;
    setPhase("answered");
    setMessage("Connected. Playing the incident voice notification.");
    // Start playback synchronously from the recipient's click so mobile
    // browsers accept it as a user-initiated action.
    beginPlayback(notification);
    try {
      await updateStatus(notification.id, "answered");
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Could not save the answered status.");
    }
  }

  async function decline() {
    if (!notification) return;
    try {
      await updateStatus(notification.id, "declined");
      answeredRef.current = false;
      setPhase("finished");
      setMessage("Call declined. No audio was played.");
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Could not decline the call.");
    }
  }

  async function endCall() {
    if (!notification) return;
    audioRef.current?.pause();
    audioRef.current = null;
    window.speechSynthesis?.cancel();
    answeredRef.current = false;
    try {
      await updateStatus(notification.id, "ended");
      setPhase("finished");
      setMessage("Call ended.");
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Could not end the call.");
    }
  }

  function replay() {
    if (!notification || !answeredRef.current) return;
    setMessage("Replaying the incident voice notification.");
    beginPlayback(notification);
  }

  function resetForNext() {
    if (notification) dismissedIdsRef.current.add(notification.id);
    audioRef.current?.pause();
    window.speechSynthesis?.cancel();
    answeredRef.current = false;
    setNotification(null);
    setPhase("waiting");
    setMessage("Keep this page open. It will ring here when a report is submitted.");
    setApiError("");
  }

  const isIncoming = phase === "incoming" && notification?.status === "ready";
  const isAnswered = phase === "answered";
  if (!notification || phase === "waiting") {
    if (!apiError) return null;
    return <aside className="call-service-warning" role="status">
      <strong>Browser call service is not responding</strong>
      <span>{apiError}</span>
      <button type="button" onClick={() => void refresh()}>Retry</button>
    </aside>;
  }
  return (
    <div className="recipient-overlay">
      <section className={`call-card recipient-call-dialog ${isIncoming ? "call-card-ringing" : ""}`} role="dialog" aria-modal="true" aria-labelledby="recipient-call-title" aria-live="polite">
        <div className={`caller-avatar ${isIncoming ? "caller-avatar-ringing" : ""}`}>NR</div>
        <p className="eyebrow">{isIncoming ? "INCOMING CALL" : isAnswered ? "CALL CONNECTED" : phase === "error" ? "MESSAGE PREPARATION FAILED" : phase === "finished" ? "CALL ENDED" : "WAITING FOR NOTIFICATION"}</p>
        <h1 id="recipient-call-title">{isIncoming ? "Namma Rakshane" : isAnswered ? "Incident notification" : phase === "error" ? "Notification unavailable" : phase === "finished" ? "You’re all set" : "Your browser is ready."}</h1>
        <p className="recipient-message">{message}</p>
        {apiError && <div className="error-banner recipient-error" role="alert"><strong>Connection note</strong><span>{apiError}</span></div>}
        {isIncoming && <div className="call-actions">
          <button className="call-action call-action-decline" onClick={() => void decline()} aria-label="Decline call"><span>×</span>Decline</button>
          <button className="call-action call-action-answer" onClick={() => void answer()} aria-label="Answer call"><span>⌕</span>Answer</button>
        </div>}
        {isAnswered && <div className="call-actions call-actions-connected">
          <button className="button button-secondary" onClick={replay}>Replay message</button>
          <button className="call-action call-action-decline" onClick={() => void endCall()}><span>■</span>End call</button>
        </div>}
        <div className="call-details">
          <div><span>Voice message · {notification.tts_mode === "browser_speech" ? "English browser voice" : notification.tts_mode === "local_macos_say" ? "English voice message" : "Kannada voice"}</span><strong>{notification.spoken_text || notification.message_text}</strong></div>
          <div><span>Location</span><strong>{notification.location}</strong></div>
          <div><span>Reported</span><strong>{notification.reported_at}</strong></div>
          <div><span>AI visual summary · unverified</span><strong>{notification.ai_summary}</strong></div>
        </div>
        {(phase === "finished" || phase === "error") && <button className="button button-secondary recipient-next" onClick={resetForNext}>Wait for next call</button>}
        <p className="prototype-call-note">This is a browser call. Audio starts only after you tap Answer. It does not dial a phone number or contact emergency services.</p>
      </section>
    </div>
  );
}
