import React, {
  useEffect,
  useState,
  useCallback,
  useRef,
  ReactNode,
} from "react"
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

const OUTPUT_MAX_CHARS = 500

// Safely stringify a workflow output: a circular reference (or any other
// JSON.stringify failure) must not break the card, and very long results are
// truncated so a huge payload can't bloat the panel.
function fmtOutput(value: unknown): string {
  let text: string
  try {
    text = JSON.stringify(value)
  } catch {
    text = String(value)
  }
  if (text === undefined) text = String(value)
  if (text.length > OUTPUT_MAX_CHARS) {
    return text.slice(0, OUTPUT_MAX_CHARS) + "…"
  }
  return text
}

// A form field counts as "filled" when the user has supplied a value or a
// non-empty default exists. Checkboxes are always optional (false is valid).
function isFieldFilled(field: HitlField, value: unknown): boolean {
  if (field.type === "checkbox") return true
  const effective = value ?? field.default
  if (effective === null || effective === undefined) return false
  // A blank number input parses to NaN; treat that as not filled.
  if (typeof effective === "number" && Number.isNaN(effective)) return false
  return String(effective).trim().length > 0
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
  // Synchronous double-submit guard. A ref (not state) so a second click in
  // the same tick — before React re-renders the button as disabled — sees the
  // flag set and bails. Reset when the request changes (below) so a re-prompt
  // is never permanently locked.
  const submittedRef = useRef(false)
  const [submitting, setSubmitting] = useState(false)

  // The same (workflow_id, topic) key can recur when a workflow re-prompts on
  // the same topic, so React reuses this component instance. Reset the inputs
  // and the submit lock whenever the underlying request actually changes,
  // otherwise the new card would stay locked and show the prior answer.
  const sig = `${req.workflow_id} ${req.topic} ${req.type} ${JSON.stringify(
    req.fields || req.options || null,
  )}`
  const prevSig = useRef<string | null>(null)
  if (prevSig.current !== sig) {
    prevSig.current = sig
    submittedRef.current = false
    if (submitting) setSubmitting(false)
    if (Object.keys(form).length > 0) setForm({})
    if (text !== "") setText("")
  }

  const setField = (name: string, value: unknown) =>
    setForm((f) => ({ ...f, [name]: value }))

  // Single entry point for the text/form Submit buttons so a stray double
  // click can't emit two responses.
  const submit = (payload: unknown) => {
    if (submittedRef.current) return
    submittedRef.current = true
    setSubmitting(true)
    onAction(payload)
  }

  // Every field is required (and must be filled) except checkboxes.
  const formComplete = (req.fields || []).every((f) =>
    isFieldFilled(f, form[f.name]),
  )

  // Materialize the values actually shown to the operator (user input merged
  // with each field's default) so the submitted payload matches what was
  // displayed and validated — a defaulted field left untouched is still sent
  // rather than silently dropped.
  const buildFormPayload = (): Record<string, unknown> => {
    const out: Record<string, unknown> = { ...form }
    for (const f of req.fields || []) {
      if (f.name in out) continue
      if (f.default !== undefined && f.default !== null) out[f.name] = f.default
    }
    return out
  }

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
            type="button"
            className="btn btn-approve"
            aria-label="Approve"
            disabled={disabled}
            onClick={() => onAction({ approved: true })}
          >
            ✓ Approve
          </button>
          <button
            type="button"
            className="btn btn-reject"
            aria-label="Reject"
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
              type="button"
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
            aria-label={req.title || "Response"}
            placeholder="Type your response…"
            value={text}
            disabled={disabled}
            onChange={(e) => setText(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-submit"
            onClick={() => submit({ text })}
            disabled={disabled || submitting || text.trim().length === 0}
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
                    aria-label={label}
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
                    aria-label={label}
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
                    aria-label={label}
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
                  aria-label={label}
                  type={field.type === "number" ? "number" : "text"}
                  value={String(val)}
                  disabled={disabled}
                  onChange={(e) =>
                    setField(
                      field.name,
                      field.type === "number"
                        ? Number(e.target.value)
                        : e.target.value,
                    )
                  }
                />
              </label>
            )
          })}
          <button
            type="button"
            className="btn btn-submit"
            disabled={disabled || submitting || !formComplete}
            onClick={() => submit(buildFormPayload())}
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
  const toggle = () => setOpen((o) => !o)

  return (
    <div className="wf-card">
      <div
        className="wf-row"
        role="button"
        tabIndex={0}
        aria-expanded={open}
        onClick={toggle}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault()
            toggle()
          }
        }}
      >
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
                <code>{fmtOutput(wf.output)}</code>
              </span>
            </div>
          )}

          <div className="steps-label">Steps</div>
          <StepTimeline steps={wf.steps || []} />

          {allowManage && (
            <div className="manage-actions">
              {active && (
                <button
                  type="button"
                  className="btn btn-sm btn-cancel"
                  aria-label="Cancel workflow"
                  onClick={() => emit("cancel", { workflow_id: wf.id })}
                >
                  Cancel
                </button>
              )}
              {(wf.status === "CANCELLED" ||
                wf.status === "ERROR" ||
                wf.status === "MAX_RECOVERY_ATTEMPTS_EXCEEDED") && (
                <button
                  type="button"
                  className="btn btn-sm btn-resume"
                  aria-label="Resume workflow"
                  onClick={() => emit("resume", { workflow_id: wf.id })}
                >
                  Resume
                </button>
              )}
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                aria-label="Fork workflow"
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

function DBOSWorkflowPanel({
  args,
  theme,
}: ComponentProps): React.ReactElement {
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
    [nonce],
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
            type="button"
            className="btn btn-sm btn-ghost"
            aria-label="Refresh"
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
