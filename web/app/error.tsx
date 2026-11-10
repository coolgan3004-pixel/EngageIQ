"use client";

import { Button, MessageBar, MessageBarBody, MessageBarTitle } from "@fluentui/react-components";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div style={{ maxWidth: 720, margin: "40px auto", display: "flex", flexDirection: "column", gap: 12 }}>
      <MessageBar intent="error" layout="multiline">
        <MessageBarBody>
          <MessageBarTitle>Could not load the dashboard</MessageBarTitle>
          {error.message}
        </MessageBarBody>
      </MessageBar>
      <div className="muted" style={{ fontSize: 13 }}>
        Make sure the EngageIQ API is running (<span className="mono">uvicorn app.presentation.api.main:app --port 8000</span>), that
        ENGAGEIQ_API_URL / ENGAGEIQ_API_KEY in <span className="mono">web/.env.local</span> match the backend, and that a sync has run at
        least once (<span className="mono">python -m app.worker.run_sync</span>).
      </div>
      <div>
        <Button appearance="primary" onClick={reset}>
          Try again
        </Button>
      </div>
    </div>
  );
}
