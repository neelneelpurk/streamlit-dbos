import React, { useEffect, useState, useCallback, ReactNode } from "react"
import {
  Streamlit,
  withStreamlitConnection,
  ComponentProps,
} from "streamlit-component-lib"
import "./styles.css"

/* ------------------------------------------------------------------ *
 * Types — mirror the dicts produced by the Python side.
 * ------------------------------------------------------------------ */

interface StepInfo {
  function_id: number
  function_name: string
  output?: unknown
  error?: string | null
  child_workflow_id?: string | null
  started_at?: number | null
  completed_at?: number | null
}

interface WorkflowInfo {
  id: string
  name: string
  status: string
  created_at?: number | null
  updated_at?: number | null
  queue_name?: string | null
  authenticated_user?: string | null
  output?: unknown
  error?: string | null
  steps?: StepInfo[]
}

interface HitlField {
  name: string
  label?: string
  type?: "text" | "number" | "textarea" | "select" | "checkbox"
  options?: string[]
  default?: unknown
}

interface HitlRequest {
  workflow_id: string
  topic: string
  // "approval" -> approve/reject buttons
  // "choice"   -> one button per option
  // "form"     -> a set of fields submitted together
  // "text"     -> a single free-text field
  type: "approval" | "choice" | "form" | "text"
  title?: string
  description?: string
  options?: string[]
  fields?: HitlField[]
}

interface PanelArgs {
  workflows: WorkflowInfo[]
  pending: HitlRequest[]
  title?: string
  show_completed?: boolean
  allow_manage?: boolean
  allow_respond?: boolean
  current_user?: string | null
  current_roles?: string[] | null
}

/* ------------------------------------------------------------------ *
 * Helpers
 * ------------------------------------------------------------------ */

const STATUS_META: Record<string, { label: string; cls: string }> = {
  PENDING: { label: "Running", cls: "badge-running" },
  ENQUEUED: { label: "Enqueued", cls: "badge-enqueued" },
  DELAYED: { label: "Delayed", cls: "badge-enqueued" },
  SUCCESS: { label: "Success", cls: "badge-success" },
  ERROR: { label: "Error", cls: "badge-error" },
  CANCELLED: { label: "Cancelled", cls: "badge-cancelled" },
  MAX_RECOVERY_ATTEMPTS_EXCEEDED: { label: "Failed", cls: "badge-error" },
}

function statusBadge(status: string): ReactNode {
  const meta = STATUS_META[status] || { label: status, cls: "badge-default" }
  return <span className={`badge ${meta.cls}`}>{meta.label}</span>
}

function fmtTime(ms?: number | null): string {
  if (!ms) return "—"
  try {
    return new Date(ms).toLocaleString()
  } catch {
    return String(ms)
  }
}

function isActive(status: string): boolean {
  return status === "PENDING" || status === "ENQUEUED" || status === "DELAYED"
}

/* ------------------------------------------------------------------ *
 * HITL action card
 * ------------------------------------------------------------------ */

function HitlCard(props: {
  req: HitlRequest
  disabled: boolean
  onAction: (payload: unknown) => void
}): React.ReactElement {
  const { req, disabled, onAction } = props
  const [form, setForm] = useState<Record<string, unknown>>({})
  const [text, setText] = useState<string>("")

  const setField = (name: string, value: unknown) =>
    setForm((f) => ({ ...f, [name]: value }))

  return (
    <div className="hitl-card">
      <div className="hitl-header">
        <span className="hitl-flag">Action required</span>
        <code className="wf-id">{req.workflow_id}</code>
      </div>
      {req.title && <div className="hitl-title">{req.title}</div>}
      {req.description && <div className="hitl-desc">{req.description}</div>}

      {disabled && (
        <div className="hitl-locked">
          🔒 You don't have permission to respond to this request.
        </div>
      )}

      {req.type === "approval" && (
        <div className="hitl-actions">
          <button
            className="btn btn-approve"
            disabled={disabled}
            onClick={() => onAction({ approved: true })}
          >
            ✓ Approve
          </button>
          <button
            className="btn btn-reject"
            disabled={disabled}
            onClick={() => onAction({ approved: false })}
          >
            ✕ Reject
          </button>
        </div>
      )}

      {req.type === "choice" && (
        <div className="hitl-actions">
          {(req.options || []).map((opt) => (
            <button
              key={opt}
              className="btn btn-choice"
              disabled={disabled}
              onClick={() => onAction({ choice: opt })}
            >
              {opt}
            </button>
          ))}
        </div>
      )}

      {req.type === "text" && (
        <div className="hitl-form">
          <textarea
            className="input"
            placeholder="Type your response…"
            value={text}
            disabled={disabled}
            onChange={(e) => setText(e.target.value)}
          />
          <button
            className="btn btn-submit"
            onClick={() => onAction({ text })}
            disabled={disabled || text.trim().length === 0}
          >
            Submit
          </button>
        </div>
      )}

      {req.type === "form" && (
        <div className="hitl-form">
          {(req.fields || []).map((field) => {
            const label = field.label || field.name
            const val = form[field.name] ?? field.default ?? ""
            if (field.type === "select") {
              return (
                <label key={field.name} className="field">
                  <span>{label}</span>
                  <select
                    className="input"
                    value={String(val)}
                    disabled={disabled}
                    onChange={(e) => setField(field.name, e.target.value)}
                  >
                    <option value="">Select…</option>
                    {(field.options || []).map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                </label>
              )
            }
            if (field.type === "checkbox") {
              return (
                <label key={field.name} className="field field-inline">
                  <input
                    type="checkbox"
                    checked={Boolean(val)}
                    disabled={disabled}
                    onChange={(e) => setField(field.name, e.target.checked)}
                  />
                  <span>{label}</span>
                </label>
              )
            }
            if (field.type === "textarea") {
              return (
                <label key={field.name} className="field">
                  <span>{label}</span>
                  <textarea
                    className="input"
                    value={String(val)}
                    disabled={disabled}
                    onChange={(e) => setField(field.name, e.target.value)}
                  />
                </label>
              )
            }
            return (
              <label key={field.name} className="field">
                <span>{label}</span>
                <input
                  className="input"
                  type={field.type === "number" ? "number" : "text"}
                  value={String(val)}
                  disabled={disabled}
                  onChange={(e) =>
                    setField(
                      field.name,
                      field.type === "number"
                        ? Number(e.target.value)
                        : e.target.value
                    )
                  }
                />
              </label>
            )
          })}
          <button
            className="btn btn-submit"
            disabled={disabled}
            onClick={() => onAction(form)}
          >
            Submit
          </button>
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ *
 * Step timeline
 * ------------------------------------------------------------------ */

function StepTimeline(props: { steps: StepInfo[] }): React.ReactElement {
  const { steps } = props
  if (!steps || steps.length === 0) {
    return <div className="steps-empty">No steps recorded yet.</div>
  }
  return (
    <ul className="timeline">
      {steps.map((s) => {
        const failed = Boolean(s.error)
        const done = s.completed_at != null
        const dotCls = failed ? "dot-error" : done ? "dot-done" : "dot-pending"
        return (
          <li key={s.function_id} className="timeline-item">
            <span className={`dot ${dotCls}`} />
            <div className="timeline-body">
              <div className="timeline-name">{s.function_name}</div>
              <div className="timeline-meta">
                {failed ? (
                  <span className="step-error">{s.error}</span>
                ) : s.child_workflow_id ? (
                  <span>child: {s.child_workflow_id}</span>
                ) : (
                  <span>{done ? "completed" : "in progress"}</span>
                )}
              </div>
            </div>
          </li>
        )
      })}
    </ul>
  )
}

/* ------------------------------------------------------------------ *
 * Workflow card
 * ------------------------------------------------------------------ */

function WorkflowCard(props: {
  wf: WorkflowInfo
  allowManage: boolean
  emit: (action: string, extra?: Record<string, unknown>) => void
}): React.ReactElement {
  const { wf, allowManage, emit } = props
  const [open, setOpen] = useState(false)
  const active = isActive(wf.status)

  return (
    <div className="wf-card">
      <div className="wf-row" onClick={() => setOpen((o) => !o)}>
        <span className={`chevron ${open ? "open" : ""}`}>▸</span>
        <span className="wf-name">{wf.name}</span>
        {statusBadge(wf.status)}
        <code className="wf-id-dim">{wf.id}</code>
        <span className="wf-spacer" />
        <span className="wf-time">{fmtTime(wf.created_at)}</span>
      </div>

      {open && (
        <div className="wf-detail">
          {wf.queue_name && (
            <div className="kv">
              <span className="k">Queue</span>
              <span className="v">{wf.queue_name}</span>
            </div>
          )}
          {wf.authenticated_user && (
            <div className="kv">
              <span className="k">Started by</span>
              <span className="v">{wf.authenticated_user}</span>
            </div>
          )}
          <div className="kv">
            <span className="k">Updated</span>
            <span className="v">{fmtTime(wf.updated_at)}</span>
          </div>
          {wf.error && (
            <div className="kv">
              <span className="k">Error</span>
              <span className="v err">{wf.error}</span>
            </div>
          )}
          {wf.output !== null && wf.output !== undefined && (
            <div className="kv">
              <span className="k">Output</span>
              <span className="v">
                <code>{JSON.stringify(wf.output)}</code>
              </span>
            </div>
          )}

          <div className="steps-label">Steps</div>
          <StepTimeline steps={wf.steps || []} />

          {allowManage && (
            <div className="manage-actions">
              {active && (
                <button
                  className="btn btn-sm btn-cancel"
                  onClick={() => emit("cancel", { workflow_id: wf.id })}
                >
                  Cancel
                </button>
              )}
              {(wf.status === "CANCELLED" ||
                wf.status === "ERROR" ||
                wf.status === "MAX_RECOVERY_ATTEMPTS_EXCEEDED") && (
                <button
                  className="btn btn-sm btn-resume"
                  onClick={() => emit("resume", { workflow_id: wf.id })}
                >
                  Resume
                </button>
              )}
              <button
                className="btn btn-sm btn-ghost"
                onClick={() => emit("fork", { workflow_id: wf.id })}
              >
                Fork
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ *
 * Root component
 * ------------------------------------------------------------------ */

function DBOSWorkflowPanel({ args, theme }: ComponentProps): React.ReactElement {
  const a = args as PanelArgs
  const workflows = a.workflows || []
  const pending = a.pending || []
  const allowManage = a.allow_manage !== false
  const allowRespond = a.allow_respond !== false
  const showCompleted = a.show_completed !== false
  const currentUser = a.current_user || null
  const currentRoles = a.current_roles || []

  // A monotonically increasing nonce makes every emitted action a *new*
  // value, so Streamlit always reruns even on repeated identical actions.
  const [nonce, setNonce] = useState(0)

  const emit = useCallback(
    (action: string, extra?: Record<string, unknown>) => {
      const next = nonce + 1
      setNonce(next)
      Streamlit.setComponentValue({ action, nonce: next, ...(extra || {}) })
    },
    [nonce]
  )

  // Keep the iframe sized to its content on every render.
  useEffect(() => {
    Streamlit.setFrameHeight()
  })

  // Apply Streamlit's theme to CSS variables for light/dark support.
  useEffect(() => {
    if (!theme) return
    const root = document.documentElement
    root.style.setProperty("--text", theme.textColor)
    root.style.setProperty("--bg", theme.backgroundColor)
    root.style.setProperty("--secondary-bg", theme.secondaryBackgroundColor)
    root.style.setProperty("--primary", theme.primaryColor)
  }, [theme])

  const visibleWorkflows = showCompleted
    ? workflows
    : workflows.filter((w) => isActive(w.status))

  return (
    <div className="panel">
      <div className="panel-head">
        <span className="panel-title">{a.title || "DBOS Workflows"}</span>
        <div className="panel-head-right">
          {currentUser && (
            <span className="user-chip" title={currentRoles.join(", ")}>
              <span className="user-name">{currentUser}</span>
              {currentRoles.map((r) => (
                <span key={r} className="role-pill">
                  {r}
                </span>
              ))}
            </span>
          )}
          <button
            className="btn btn-sm btn-ghost"
            onClick={() => emit("refresh")}
            title="Refresh from the database"
          >
            ⟳ Refresh
          </button>
        </div>
      </div>

      {pending.length > 0 && (
        <div className="hitl-section">
          {pending.map((req) => (
            <HitlCard
              key={`${req.workflow_id}:${req.topic}`}
              req={req}
              disabled={!allowRespond}
              onAction={(payload) =>
                emit("respond", {
                  workflow_id: req.workflow_id,
                  topic: req.topic,
                  response_type: req.type,
                  payload,
                })
              }
            />
          ))}
        </div>
      )}

      <div className="wf-list">
        {visibleWorkflows.length === 0 ? (
          <div className="empty">No workflows to show.</div>
        ) : (
          visibleWorkflows.map((wf) => (
            <WorkflowCard
              key={wf.id}
              wf={wf}
              allowManage={allowManage}
              emit={emit}
            />
          ))
        )}
      </div>
    </div>
  )
}

export default withStreamlitConnection(DBOSWorkflowPanel)
