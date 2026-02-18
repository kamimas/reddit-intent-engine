"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getStrategy, getContext } from "@/lib/api";
import { AuthGuard } from "@/components/AuthGuard";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import {
  Search,
  Hash,
  ArrowLeft,
  Loader2,
  Target,
  Zap,
  AlertTriangle,
  XCircle,
  Brain,
  FileText,
} from "lucide-react";

const TIER_CONFIG: Record<string, { label: string; color: string }> = {
  core: { label: "Core", color: "text-green-400 bg-green-500/10 border-green-500/20" },
  explore: { label: "Explore", color: "text-blue-400 bg-blue-500/10 border-blue-500/20" },
  probation: { label: "Probation", color: "text-yellow-400 bg-yellow-500/10 border-yellow-500/20" },
  retired: { label: "Retired", color: "text-muted-foreground bg-muted border-border" },
};

function TierBadge({ tier }: { tier: string }) {
  const config = TIER_CONFIG[tier] || TIER_CONFIG.explore;
  return (
    <Badge variant="outline" className={`text-[10px] ${config.color}`}>
      {config.label}
    </Badge>
  );
}

function ScoreBar({ score }: { score: number }) {
  const pct = Math.round(score * 100);
  const color = pct >= 60 ? "bg-green-500" : pct >= 30 ? "bg-yellow-500" : "bg-muted-foreground";
  return (
    <div className="flex items-center gap-2 min-w-[100px]">
      <div className="flex-1 h-1.5 bg-muted rounded-full overflow-hidden">
        <div className={`h-full ${color} rounded-full`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-muted-foreground w-8 text-right">{pct}%</span>
    </div>
  );
}

function timeAgo(iso: string | null): string {
  if (!iso) return "never";
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

export default function StrategyPage() {
  const router = useRouter();
  const [data, setData] = useState<any>(null);
  const [contextMd, setContextMd] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"queries" | "subreddits" | "context">("queries");

  useEffect(() => {
    Promise.all([
      getStrategy().catch(() => null),
      getContext().catch(() => null),
    ]).then(([strategyData, contextData]) => {
      if (!strategyData) {
        router.replace("/setup");
        return;
      }
      setData(strategyData);
      if (contextData) setContextMd(contextData.content);
      setLoading(false);
    });
  }, [router]);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen gap-3">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        <span className="text-sm text-muted-foreground">Loading strategy...</span>
      </div>
    );
  }

  if (!data) return null;

  const queries = data.queries || [];
  const subreddits = data.subreddits || [];

  const queriesByTier = {
    core: queries.filter((q: any) => q.tier === "core"),
    explore: queries.filter((q: any) => q.tier === "explore"),
    probation: queries.filter((q: any) => q.tier === "probation"),
    retired: queries.filter((q: any) => q.tier === "retired"),
  };

  const subsByTier = {
    core: subreddits.filter((s: any) => s.tier === "core"),
    explore: subreddits.filter((s: any) => s.tier === "explore"),
    probation: subreddits.filter((s: any) => s.tier === "probation"),
    retired: subreddits.filter((s: any) => s.tier === "retired"),
  };

  return (
    <AuthGuard>
    <div className="min-h-screen bg-background">
      {/* Header */}
      <header className="sticky top-0 z-10 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto max-w-4xl flex items-center justify-between px-4 py-3">
          <div className="flex items-center gap-3">
            <Button variant="ghost" size="sm" onClick={() => router.push("/leads")} className="gap-1.5">
              <ArrowLeft className="h-3.5 w-3.5" />
              Leads
            </Button>
            <h1 className="text-lg font-bold">Strategy</h1>
          </div>
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span>{data.total_runs} runs</span>
            {data.last_evolution_at && (
              <>
                <span className="text-muted-foreground/30">|</span>
                <Brain className="h-3 w-3" />
                <span>Evolved {timeAgo(data.last_evolution_at)}</span>
              </>
            )}
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-4xl px-4 py-6 space-y-6">
        {/* Summary cards */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Card>
            <CardContent className="p-3 flex items-center gap-3">
              <div className="rounded-lg bg-muted p-2">
                <Search className="h-4 w-4 text-muted-foreground" />
              </div>
              <div>
                <div className="text-2xl font-bold">{queries.length}</div>
                <div className="text-xs text-muted-foreground">Queries</div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-3 flex items-center gap-3">
              <div className="rounded-lg bg-muted p-2">
                <Hash className="h-4 w-4 text-muted-foreground" />
              </div>
              <div>
                <div className="text-2xl font-bold">{subreddits.length}</div>
                <div className="text-xs text-muted-foreground">Subreddits</div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-3 flex items-center gap-3">
              <div className="rounded-lg bg-green-500/10 p-2">
                <Zap className="h-4 w-4 text-green-400" />
              </div>
              <div>
                <div className="text-2xl font-bold">{queriesByTier.core.length + subsByTier.core.length}</div>
                <div className="text-xs text-muted-foreground">Core</div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardContent className="p-3 flex items-center gap-3">
              <div className="rounded-lg bg-yellow-500/10 p-2">
                <Target className="h-4 w-4 text-yellow-400" />
              </div>
              <div>
                <div className="text-2xl font-bold">
                  {queries.reduce((s: number, q: any) => s + q.total_leads_found, 0) +
                    subreddits.reduce((s: number, q: any) => s + q.total_leads_found, 0)}
                </div>
                <div className="text-xs text-muted-foreground">Total Leads</div>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Tab selector */}
        <div className="flex gap-1 border-b pb-2">
          <Button
            variant={tab === "queries" ? "default" : "ghost"}
            size="sm"
            onClick={() => setTab("queries")}
            className="gap-1.5"
          >
            <Search className="h-3.5 w-3.5" />
            Queries
            <Badge variant={tab === "queries" ? "outline" : "secondary"} className="text-[10px] px-1.5 py-0 h-4">
              {queries.length}
            </Badge>
          </Button>
          <Button
            variant={tab === "subreddits" ? "default" : "ghost"}
            size="sm"
            onClick={() => setTab("subreddits")}
            className="gap-1.5"
          >
            <Hash className="h-3.5 w-3.5" />
            Subreddits
            <Badge variant={tab === "subreddits" ? "outline" : "secondary"} className="text-[10px] px-1.5 py-0 h-4">
              {subreddits.length}
            </Badge>
          </Button>
          <Button
            variant={tab === "context" ? "default" : "ghost"}
            size="sm"
            onClick={() => setTab("context")}
            className="gap-1.5"
          >
            <FileText className="h-3.5 w-3.5" />
            Context
          </Button>
        </div>

        {/* Queries tab */}
        {tab === "queries" && (
          <div className="space-y-4">
            {(["core", "explore", "probation", "retired"] as const).map((tier) => {
              const items = queriesByTier[tier];
              if (items.length === 0) return null;
              return (
                <div key={tier}>
                  <div className="flex items-center gap-2 mb-2">
                    <TierBadge tier={tier} />
                    <span className="text-xs text-muted-foreground">{items.length} queries</span>
                  </div>
                  <div className="space-y-1">
                    {items.map((q: any) => (
                      <div
                        key={q.query}
                        className="flex items-center justify-between px-3 py-2 rounded-lg border bg-card hover:bg-accent/50 transition-colors"
                      >
                        <div className="flex-1 min-w-0">
                          <span className="text-sm font-mono">{q.query}</span>
                          <div className="flex items-center gap-3 mt-0.5 text-[11px] text-muted-foreground">
                            <span>{q.times_run} runs</span>
                            <span>{q.total_leads_found} leads</span>
                            {q.avg_intent_score > 0 && (
                              <span>avg {(q.avg_intent_score * 100).toFixed(0)}%</span>
                            )}
                            <span>{timeAgo(q.last_run_at)}</span>
                            {q.source !== "llm_generated" && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5">
                                {q.source === "user_provided" ? "manual" : q.source}
                              </Badge>
                            )}
                          </div>
                        </div>
                        <ScoreBar score={q.score} />
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Subreddits tab */}
        {tab === "subreddits" && (
          <div className="space-y-4">
            {(["core", "explore", "probation", "retired"] as const).map((tier) => {
              const items = subsByTier[tier];
              if (items.length === 0) return null;
              return (
                <div key={tier}>
                  <div className="flex items-center gap-2 mb-2">
                    <TierBadge tier={tier} />
                    <span className="text-xs text-muted-foreground">{items.length} subreddits</span>
                  </div>
                  <div className="space-y-1">
                    {items.map((s: any) => (
                      <div
                        key={s.name}
                        className="flex items-center justify-between px-3 py-2 rounded-lg border bg-card hover:bg-accent/50 transition-colors"
                      >
                        <div className="flex-1 min-w-0">
                          <span className="text-sm font-medium">r/{s.name}</span>
                          <div className="flex items-center gap-3 mt-0.5 text-[11px] text-muted-foreground">
                            <span>{s.times_scanned} scans</span>
                            <span>{s.total_leads_found} leads</span>
                            {s.avg_intent_score > 0 && (
                              <span>avg {(s.avg_intent_score * 100).toFixed(0)}%</span>
                            )}
                            {s.lead_density > 0 && (
                              <span>{(s.lead_density * 100).toFixed(1)}% density</span>
                            )}
                            <span>{timeAgo(s.last_scanned_at)}</span>
                            {s.source === "discovered" && (
                              <Badge variant="outline" className="text-[9px] px-1 py-0 h-3.5">
                                discovered
                              </Badge>
                            )}
                          </div>
                        </div>
                        <ScoreBar score={s.score} />
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Context tab */}
        {tab === "context" && (
          <div className="space-y-4">
            {contextMd ? (
              <div className="rounded-lg border bg-card p-4">
                <pre className="text-sm whitespace-pre-wrap font-mono leading-relaxed text-foreground/90">
                  {contextMd}
                </pre>
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center py-16 text-center">
                <div className="rounded-full bg-muted p-4 mb-4">
                  <FileText className="h-8 w-8 text-muted-foreground" />
                </div>
                <h3 className="text-lg font-semibold mb-1">No context file yet</h3>
                <p className="text-sm text-muted-foreground">
                  Set up your business first to generate the context file.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
    </AuthGuard>
  );
}
