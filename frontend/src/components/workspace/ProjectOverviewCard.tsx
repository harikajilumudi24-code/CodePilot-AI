import { isRunActive, type AgentRun, type Project, type WebServerStatus } from "../../types/api";

interface ProjectOverviewCardProps {
  project: Project;
  activeRun: AgentRun | null;
  latestRun: AgentRun | null;
  isRunningSandbox: boolean;
  webServerStatus?: WebServerStatus | null;
  onOpenSettings: () => void;
}

export function ProjectOverviewCard({
  project,
  activeRun,
  latestRun,
  isRunningSandbox,
  webServerStatus = null,
  onOpenSettings,
}: ProjectOverviewCardProps) {
  const effectiveRun = activeRun ?? latestRun;

  let badgeLabel = "Ready";
  let badgeClass = "border-emerald-500/30 bg-emerald-500/15 text-emerald-300";
  let dotClass = "bg-emerald-400";

  if (webServerStatus?.status === "running") {
    badgeLabel = "Web Running";
    badgeClass = "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    dotClass = "animate-pulse bg-emerald-400";
  } else if (isRunningSandbox) {
    badgeLabel = "Executing";
    badgeClass = "border-indigo-500/40 bg-indigo-500/15 text-indigo-300";
    dotClass = "animate-pulse bg-indigo-400";
  } else if (effectiveRun && isRunActive(effectiveRun.status)) {
    badgeLabel = "Running";
    badgeClass = "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    dotClass = "animate-pulse bg-emerald-400";
  } else if (effectiveRun?.status === "completed") {
    badgeLabel = "Completed";
    badgeClass = "border-emerald-500/30 bg-emerald-500/15 text-emerald-300";
    dotClass = "bg-emerald-400";
  } else if (
    effectiveRun?.status === "failed" ||
    effectiveRun?.status === "completed_with_failures"
  ) {
    badgeLabel = "Needs Fix";
    badgeClass = "border-rose-500/30 bg-rose-500/15 text-rose-300";
    dotClass = "bg-rose-400";
  } else if (effectiveRun?.status === "cancelled") {
    badgeLabel = "Cancelled";
    badgeClass = "border-amber-500/30 bg-amber-500/15 text-amber-300";
    dotClass = "bg-amber-400";
  }

  return (
    <section className="shrink-0 rounded-xl border border-[#222736] bg-[#121620] p-3.5">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold tracking-tight text-slate-100">
          Project Overview
        </h2>
        <button
          type="button"
          onClick={onOpenSettings}
          title="Edit project settings"
          className="text-[11px] text-slate-400 transition hover:text-indigo-300"
        >
          Edit
        </button>
      </div>

      <div className="mt-3 flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#283149] bg-[#171d2d] text-xs font-bold text-amber-300">
          Py
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-slate-100">
            {project.name}
          </p>
          <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-slate-400">
            {project.description?.trim() || `Workspace runtime: ${project.runtime}`}
          </p>
        </div>
      </div>

      <div className="mt-3.5 flex items-center justify-between border-t border-[#1e2433] pt-3">
        <span className="text-xs text-slate-400">Run Status</span>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badgeClass}`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} />
          {badgeLabel}
        </span>
      </div>
    </section>
  );
}
