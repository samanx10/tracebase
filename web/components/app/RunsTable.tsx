import Link from "next/link";

import { RunStatus } from "@/components/app/StatusBadge";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatCount, formatDuration, formatCost } from "@/lib/format";
import type { RunSummary } from "@/lib/runs";

/** Runs as a table. The whole row opens the run (a stretched link on the id). */
export function RunsTable({ runs }: { runs: RunSummary[] }) {
  return (
    <Card className="gap-0 overflow-hidden py-0">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Run</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Version</TableHead>
            <TableHead className="text-right">Duration</TableHead>
            <TableHead className="text-right">Tokens</TableHead>
            <TableHead className="text-right">Cost</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody className="font-mono text-xs">
          {runs.map((run) => (
            <TableRow key={run.id} className="relative cursor-pointer">
              <TableCell>
                <Link
                  href={`/app/runs/${run.id}`}
                  className="text-fg after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring"
                >
                  {run.id}
                </Link>
              </TableCell>
              <TableCell>
                <RunStatus status={run.status} />
              </TableCell>
              <TableCell className="text-muted">
                {run.agent_name} v{run.version}
              </TableCell>
              <TableCell className="text-right text-muted">
                {run.duration_ms === null ? "—" : formatDuration(run.duration_ms)}
              </TableCell>
              <TableCell className="text-right text-muted">{formatCount(run.input_tokens + run.output_tokens)}</TableCell>
              <TableCell className="text-right text-muted">
                {formatCost(run.cost_usd)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
}
