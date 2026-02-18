"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  getLeads,
  getLeadStats,
  getMonitorStatus,
  triggerRun,
  controlScheduler,
} from "@/lib/api";
import { AuthGuard } from "@/components/AuthGuard";
import { LeadCard } from "@/components/LeadCard";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import type { Lead, LeadStats, SchedulerStatus } from "@/lib/types";
import {
  Target,
  Sparkles,
  CheckCircle2,
  XCircle,
  TrendingUp,
  Play,
  Loader2,
  Settings,
  Inbox,
  Search,
  Power,
  Brain,
} from "lucide-react";

const STATUS_FILTERS = ["all", "new", "approved", "dismissed"] as const;

export default function LeadsPage() {
  const router = useRouter();
  const [leads, setLeads] = useState<Lead[]>([]);
  const [stats, setStats] = useState<LeadStats | null>(null);
  const [scheduler, setScheduler] = useState<SchedulerStatus | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("new");
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  const fetchData = useCallback(async () => {
    try {
      const [leadsRes, statsRes, schedRes] = await Promise.all([
        getLeads({
          status: statusFilter === "all" ? undefined : statusFilter,
          limit: 50,
        }),
        getLeadStats(),
        getMonitorStatus(),
      ]);
      setLeads(leadsRes.leads as Lead[]);
      setStats(statsRes);
      setScheduler(schedRes);
    } catch (err: any) {
      if (err.message?.includes("No business context")) {
        router.replace("/setup");
      }
    } finally {
      setLoading(false);
    }
  }, [statusFilter, router]);

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 15000);
    return () => clearInterval(interval);
  }, [fetchData]);

  const handleRunNow = async () => {
    setRunning(true);
    try {
      await triggerRun();
    } catch {
      // may already be running
    }
    const poll = setInterval(async () => {
      const s = await getMonitorStatus();
      setScheduler(s);
      if (!s.is_run_active) {
        clearInterval(poll);
        setRunning(false);
        fetchData();
      }
    }, 5000);
  };

  const handleToggleScheduler = async () => {
    if (!scheduler) return;
    if (scheduler.running) {
      await controlScheduler("stop");
    } else {
      await controlScheduler("start");
    }
    const s = await getMonitorStatus();
    setScheduler(s);
  };

  const filterCount = (status: string): number | undefined => {
    if (!stats) return undefined;
    if (status === "all") return stats.total;
    if (status === "new") return stats.new;
    if (status === "approved") return stats.approved;
    if (status === "dismissed") return stats.dismissed;
    return undefined;
  };

  if (loading) {
    return (
      <AuthGuard>
        <div className="flex flex-col items-center justify-center min-h-screen gap-3">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          <span className="text-sm text-muted-foreground">Loading leads...</span>
        </div>
      </AuthGuard>
    );
  }

  return (
    <AuthGuard>
    <div className="min-h-screen bg-background">
      {/* Header */}
      <header className="sticky top-0 z-10 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto max-w-4xl flex items-center justify-between px-4 py-3">
          <h1 className="text-lg font-bold">Reddit Intent Engine</h1>
          <div className="flex items-center gap-2">
            {scheduler && (
              <Button
                variant="ghost"
                size="sm"
                onClick={handleToggleScheduler}
                className={`gap-1.5 ${scheduler.running ? "text-green-400" : "text-muted-foreground"}`}
              >
                <Power className="h-3.5 w-3.5" />
                Auto: {scheduler.running ? "ON" : "OFF"}
              </Button>
            )}
            <Button
              variant="default"
              size="sm"
              onClick={handleRunNow}
              disabled={running || scheduler?.is_run_active}
              className="gap-1.5"
            >
              {running || scheduler?.is_run_active ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Running...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" />
                  Run Now
                </>
              )}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => router.push("/strategy")}
              className="gap-1.5"
            >
              <Brain className="h-3.5 w-3.5" />
              Strategy
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => router.push("/setup")}
              className="gap-1.5"
            >
              <Settings className="h-3.5 w-3.5" />
              Settings
            </Button>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-4xl px-4 py-6 space-y-6">
        {/* Stats */}
        {stats && (
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            <Card>
              <CardContent className="p-3 flex items-center gap-3">
                <div className="rounded-lg bg-muted p-2">
                  <Target className="h-4 w-4 text-muted-foreground" />
                </div>
                <div>
                  <div className="text-2xl font-bold">{stats.total}</div>
                  <div className="text-xs text-muted-foreground">
                    Total Leads
                  </div>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-3 flex items-center gap-3">
                <div className="rounded-lg bg-green-500/10 p-2">
                  <Sparkles className="h-4 w-4 text-green-400" />
                </div>
                <div>
                  <div className="text-2xl font-bold text-green-400">
                    {stats.new}
                  </div>
                  <div className="text-xs text-muted-foreground">New</div>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-3 flex items-center gap-3">
                <div className="rounded-lg bg-blue-500/10 p-2">
                  <CheckCircle2 className="h-4 w-4 text-blue-400" />
                </div>
                <div>
                  <div className="text-2xl font-bold">{stats.approved}</div>
                  <div className="text-xs text-muted-foreground">Approved</div>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-3 flex items-center gap-3">
                <div className="rounded-lg bg-muted p-2">
                  <XCircle className="h-4 w-4 text-muted-foreground" />
                </div>
                <div>
                  <div className="text-2xl font-bold">{stats.dismissed}</div>
                  <div className="text-xs text-muted-foreground">Dismissed</div>
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-3 flex items-center gap-3">
                <div className="rounded-lg bg-yellow-500/10 p-2">
                  <TrendingUp className="h-4 w-4 text-yellow-400" />
                </div>
                <div>
                  <div className="text-2xl font-bold">
                    {(stats.avg_intent_score * 100).toFixed(0)}%
                  </div>
                  <div className="text-xs text-muted-foreground">
                    Avg Intent
                  </div>
                </div>
              </CardContent>
            </Card>
          </div>
        )}

        {/* Top subreddits */}
        {stats && stats.top_subreddits.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">Top subs:</span>
            {stats.top_subreddits.map((s) => (
              <Badge key={s.name} variant="outline" className="text-xs">
                r/{s.name} ({s.count})
              </Badge>
            ))}
          </div>
        )}

        {/* Filter tabs with counts */}
        <div className="flex gap-1 border-b pb-2">
          {STATUS_FILTERS.map((f) => {
            const count = filterCount(f);
            return (
              <Button
                key={f}
                variant={statusFilter === f ? "default" : "ghost"}
                size="sm"
                onClick={() => setStatusFilter(f)}
                className="capitalize gap-1.5"
              >
                {f}
                {count !== undefined && count > 0 && (
                  <Badge
                    variant={statusFilter === f ? "outline" : "secondary"}
                    className="text-[10px] px-1.5 py-0 h-4 min-w-[1.25rem] justify-center"
                  >
                    {count}
                  </Badge>
                )}
              </Button>
            );
          })}
        </div>

        {/* Lead list / empty states */}
        {leads.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-center">
            {statusFilter === "new" ? (
              <>
                <div className="rounded-full bg-muted p-4 mb-4">
                  <Inbox className="h-8 w-8 text-muted-foreground" />
                </div>
                <h3 className="text-lg font-semibold mb-1">No new leads yet</h3>
                <p className="text-sm text-muted-foreground mb-4 max-w-sm">
                  Run the engine to scan Reddit for high-intent posts matching
                  your business.
                </p>
                <Button
                  onClick={handleRunNow}
                  disabled={running || scheduler?.is_run_active}
                  className="gap-2"
                >
                  {running || scheduler?.is_run_active ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Running...
                    </>
                  ) : (
                    <>
                      <Play className="h-4 w-4" />
                      Run Now
                    </>
                  )}
                </Button>
              </>
            ) : statusFilter === "all" ? (
              <>
                <div className="rounded-full bg-muted p-4 mb-4">
                  <Search className="h-8 w-8 text-muted-foreground" />
                </div>
                <h3 className="text-lg font-semibold mb-1">No leads found</h3>
                <p className="text-sm text-muted-foreground mb-4 max-w-sm">
                  Run the engine to start discovering high-intent Reddit posts.
                </p>
                <Button
                  onClick={handleRunNow}
                  disabled={running || scheduler?.is_run_active}
                  className="gap-2"
                >
                  <Play className="h-4 w-4" />
                  Run Now
                </Button>
              </>
            ) : (
              <>
                <div className="rounded-full bg-muted p-4 mb-4">
                  <Inbox className="h-8 w-8 text-muted-foreground" />
                </div>
                <h3 className="text-lg font-semibold mb-1">
                  No {statusFilter} leads
                </h3>
                <p className="text-sm text-muted-foreground max-w-sm">
                  {statusFilter === "approved"
                    ? "Approve leads from the \"New\" tab to see them here."
                    : "Dismissed leads will appear here."}
                </p>
              </>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            {leads.map((lead) => (
              <LeadCard key={lead.id} lead={lead} onStatusChange={fetchData} />
            ))}
          </div>
        )}
      </div>
    </div>
    </AuthGuard>
  );
}
