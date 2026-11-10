"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { RAG_COLOR, formatDate } from "@/lib/format";
import type { ProjectDetail, SprintRow } from "@/lib/types";

const AXIS = { fontSize: 11, fill: "#616161" };

function Empty({ text, height }: { text: string; height: number }) {
  return (
    <div className="muted" style={{ height, display: "grid", placeItems: "center", fontSize: 13 }}>
      {text}
    </div>
  );
}

export function PortfolioTrendChart({ data, bands }: { data: { date: string; avg_score: number }[]; bands?: { healthy: number; atRisk: number } }) {
  if (data.length < 2) return <Empty height={180} text="The portfolio trend appears after a few daily refreshes." />;
  return (
    <ResponsiveContainer width="100%" height={180}>
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
        <CartesianGrid stroke="#f0f0f0" />
        <XAxis dataKey="date" tickFormatter={(d: string) => formatDate(d)} tick={AXIS} />
        <YAxis domain={[0, 100]} tick={AXIS} />
        <Tooltip labelFormatter={(d) => formatDate(String(d), true)} />
        {bands && <ReferenceLine y={bands.healthy} stroke={RAG_COLOR.green} strokeDasharray="4 4" />}
        {bands && <ReferenceLine y={bands.atRisk} stroke={RAG_COLOR.red} strokeDasharray="4 4" />}
        <Line type="monotone" dataKey="avg_score" name="Avg health" stroke="#2b3a8c" strokeWidth={2} dot={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function HealthTrendChart({ data }: { data: ProjectDetail["trend"] }) {
  if (data.length < 2) return <Empty height={220} text="The health trend appears after a few daily refreshes." />;
  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
        <CartesianGrid stroke="#f0f0f0" />
        <XAxis dataKey="date" tickFormatter={(d: string) => formatDate(d)} tick={AXIS} />
        <YAxis domain={[0, 100]} tick={AXIS} />
        <Tooltip labelFormatter={(d) => formatDate(String(d), true)} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Line type="monotone" dataKey="score" name="Health" stroke="#1b1f3b" strokeWidth={3} dot={false} connectNulls />
        <Line type="monotone" dataKey="commitment" name="Commitment" stroke="#2b88d8" dot={false} connectNulls />
        <Line type="monotone" dataKey="delivery" name="Delivery" stroke="#8764b8" dot={false} connectNulls />
        <Line type="monotone" dataKey="resource" name="Resource" stroke="#00a5a5" dot={false} connectNulls />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function SprintCommitmentChart({ sprints }: { sprints: SprintRow[] }) {
  const rows = sprints.filter((s) => s.committed !== null);
  if (rows.length === 0) return <Empty height={220} text="No sprint commitments recorded." />;
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
        <CartesianGrid stroke="#f0f0f0" vertical={false} />
        <XAxis dataKey="name" tick={{ ...AXIS, fontSize: 10 }} interval={0} angle={-20} textAnchor="end" height={50} />
        <YAxis tick={AXIS} />
        <Tooltip />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="committed" name="Committed pts" fill="#c7cdf5" />
        <Bar dataKey="completed" name="Completed pts" fill="#2b3a8c" />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function DeliveryQualityChart({ sprints }: { sprints: SprintRow[] }) {
  const rows = sprints.filter((s) => s.crc !== null || s.bouncebacks !== null || s.defects !== null);
  if (rows.length === 0) return <Empty height={220} text="No CRC / bounceback / defect data in the workbook yet." />;
  return (
    <ResponsiveContainer width="100%" height={220}>
      <ComposedChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: -18 }}>
        <CartesianGrid stroke="#f0f0f0" vertical={false} />
        <XAxis dataKey="name" tick={{ ...AXIS, fontSize: 10 }} interval={0} angle={-20} textAnchor="end" height={50} />
        <YAxis tick={AXIS} allowDecimals={false} />
        <Tooltip />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="peer_crc" name="Peer CRC" stackId="crc" fill="#b4a0d8" />
        <Bar dataKey="onsite_crc" name="Onsite CRC" stackId="crc" fill="#8764b8" />
        <Bar dataKey="client_crc" name="Client CRC" stackId="crc" fill="#5c2e91" />
        <Line type="monotone" dataKey="bouncebacks" name="Bouncebacks" stroke={RAG_COLOR.amber} strokeWidth={2} />
        <Line type="monotone" dataKey="defects" name="Defects" stroke={RAG_COLOR.red} strokeWidth={2} />
        <Line type="monotone" dataKey="external_defects" name="Client-found" stroke="#750b1c" strokeDasharray="4 3" />
      </ComposedChart>
    </ResponsiveContainer>
  );
}
