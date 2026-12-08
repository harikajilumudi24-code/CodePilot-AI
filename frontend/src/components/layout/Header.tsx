import type { HealthResponse, Project } from "../../types/api";

export type TopNavSection = "home" | "projects" | "recent" | "settings";

interface HeaderProps {
  health: HealthResponse | null;
  healthError: string | null;
  isCheckingHealth: boolean;
  selectedProject: Project | null;
  activeNav: TopNavSection;
  onSelectNav: (section: TopNavSection) => void;
  onRefreshHealth: () => void;
  onToggleSidebar: () => void;
}

export function Header({
  health,
  healthError,
  isCheckingHealth,
  selectedProject,
  activeNav,
  onSelectNav,
  onRefreshHealth,
  onToggleSidebar,
}: HeaderProps) {
  const isHealthy = health?.status === "ok" && health.database === "connected";
  const avatarInitial = selectedProject?.name?.trim()?.charAt(0)?.toUpperCase() || "C";

  const navButtonClass = (section: TopNavSection) =>
    `flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
      activeNav === section
        ? "border border-[#2f3959] bg-[#1a2033] text-white shadow-sm shadow-indigo-950/30"
        : "border border-transparent text-slate-400 hover:bg-[#161b29] hover:text-slate-200"
    }`;

  return (
    <header className="flex h-12 shrink-0 items-center justify-between border-b border-[#1e2433] bg-[#0e121b] px-3 sm:px-4">
      {/* Left: Brand + Primary Navigation */}
      <div className="flex items-center gap-3 sm:gap-5">
        <button
          type="button"
          onClick={onToggleSidebar}
          aria-label="Toggle Explorer sidebar"
          className="rounded-lg border border-[#252c40] bg-[#161b29] px-2 py-1 text-xs font-medium text-slate-200 hover:bg-[#1e2538] lg:hidden"
        >
          Explorer
        </button>

        <button
          type="button"
          onClick={() => onSelectNav("home")}
          className="flex items-center gap-2.5 text-left focus:outline-none"
        >
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-sm shadow-indigo-600/30">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="h-4 w-4"
              aria-hidden="true"
            >
              <path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z" />
              <path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z" />
              <path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0" />
              <path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5" />
            </svg>
          </div>
          <span className="text-sm font-semibold tracking-tight text-slate-100">
            CodePilot AI
          </span>
        </button>

        <nav className="hidden items-center gap-1 md:flex" aria-label="Primary navigation">
          <button
            type="button"
            onClick={() => onSelectNav("home")}
            className={navButtonClass("home")}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.9"
              className="h-3.5 w-3.5 text-indigo-400"
              aria-hidden="true"
            >
              <path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
              <polyline points="9 22 9 12 15 12 15 22" />
            </svg>
            Home
          </button>

          <button
            type="button"
            onClick={() => onSelectNav("projects")}
            className={navButtonClass("projects")}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.9"
              className="h-3.5 w-3.5"
              aria-hidden="true"
            >
              <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
            </svg>
            My Projects
          </button>

          <button
            type="button"
            onClick={() => onSelectNav("recent")}
            className={navButtonClass("recent")}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.9"
              className="h-3.5 w-3.5"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="10" />
              <polyline points="12 6 12 12 16 14" />
            </svg>
            Recent
          </button>

          <button
            type="button"
            onClick={() => onSelectNav("settings")}
            className={navButtonClass("settings")}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.9"
              className="h-3.5 w-3.5"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
            </svg>
            Settings
          </button>
        </nav>
      </div>

      {/* Right: Backend Health Status + Refresh + Workspace Badge */}
      <div className="flex items-center gap-2.5">
        <div
          className="flex items-center gap-2 rounded-full border border-[#222736] bg-[#121620] px-2.5 py-1 text-[11px]"
          title={health?.database_error ?? healthError ?? "Backend and MySQL health"}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              isCheckingHealth
                ? "animate-pulse bg-amber-400"
                : isHealthy
                  ? "bg-emerald-400"
                  : "bg-rose-500"
            }`}
          />
          <span className="hidden text-slate-300 sm:inline">
            {isCheckingHealth
              ? "Checking API"
              : isHealthy
                ? health.supported_runtimes[0]?.id ?? "python-3.11"
                : health
                  ? `Degraded (${health.database})`
                  : "Offline"}
          </span>
        </div>

        <button
          type="button"
          onClick={onRefreshHealth}
          disabled={isCheckingHealth}
          title="Refresh API and Docker health status"
          aria-label="Refresh API health"
          className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#222736] bg-[#121620] text-slate-300 transition hover:border-[#2e364d] hover:bg-[#191f2e] hover:text-white disabled:opacity-50"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            className={`h-3.5 w-3.5 ${isCheckingHealth ? "animate-spin" : ""}`}
            aria-hidden="true"
          >
            <polyline points="23 4 23 10 17 10" />
            <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
          </svg>
        </button>

        <button
          type="button"
          onClick={() => onSelectNav("projects")}
          title={selectedProject ? `Active project: ${selectedProject.name}` : "Select a project"}
          className="flex h-7 w-7 items-center justify-center rounded-full border border-[#2f3959] bg-[#1d2438] text-xs font-semibold text-indigo-200 transition hover:bg-[#26304b]"
        >
          {avatarInitial}
        </button>
      </div>
    </header>
  );
}
