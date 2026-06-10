import React from "react"
import { createRoot } from "react-dom/client"
import DBOSWorkflowPanel from "./DBOSWorkflowPanel"

const container = document.getElementById("root")!
const root = createRoot(container)
root.render(
  <React.StrictMode>
    <DBOSWorkflowPanel />
  </React.StrictMode>
)
