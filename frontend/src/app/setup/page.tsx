"use client";

import { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { postBusiness, scrapeWebsite, getSettings, updateSettings } from "@/lib/api";
import { AuthGuard } from "@/components/AuthGuard";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  Globe,
  Loader2,
  CheckCircle2,
  ArrowRight,
  Sparkles,
  RotateCcw,
  MessageSquare,
} from "lucide-react";

export default function SetupPage() {
  const router = useRouter();
  const [step, setStep] = useState<1 | 2>(1);

  // URL auto-fill
  const [urlInput, setUrlInput] = useState("");
  const [scraping, setScraping] = useState(false);
  const [scrapeError, setScrapeError] = useState("");
  const [scraped, setScraped] = useState(false);

  // Form
  const [form, setForm] = useState({
    name: "",
    description: "",
    problems_solved: "",
    competitors: "",
    target_audience: "",
    tone: "helpful, casual, not salesy",
    additional_context: "",
  });

  // Reddit username
  const [redditUsername, setRedditUsername] = useState("");
  const [savingUsername, setSavingUsername] = useState(false);
  const [usernameSaved, setUsernameSaved] = useState(false);

  useEffect(() => {
    getSettings()
      .then((s) => setRedditUsername(s.reddit_username || ""))
      .catch(() => {});
  }, []);

  const handleSaveUsername = async () => {
    if (!redditUsername.trim()) return;
    setSavingUsername(true);
    try {
      await updateSettings({ reddit_username: redditUsername.trim() });
      setUsernameSaved(true);
      setTimeout(() => setUsernameSaved(false), 3000);
    } finally {
      setSavingUsername(false);
    }
  };

  // Submission
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{
    queries: string[];
    subreddits: string[];
  } | null>(null);

  const handleScrape = async () => {
    if (!urlInput.trim()) return;
    setScraping(true);
    setScrapeError("");
    setScraped(false);
    try {
      const data = await scrapeWebsite(urlInput);
      setForm((prev) => ({
        ...prev,
        name: data.name || prev.name,
        description: data.description || prev.description,
        problems_solved:
          data.problems_solved.length > 0
            ? data.problems_solved.join("\n")
            : prev.problems_solved,
        competitors:
          data.competitors.length > 0
            ? data.competitors.join(", ")
            : prev.competitors,
        target_audience: data.target_audience || prev.target_audience,
      }));
      setScraped(true);
      setTimeout(() => setScraped(false), 5000);
    } catch (err: any) {
      setScrapeError(err.message || "Could not analyze website");
    } finally {
      setScraping(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");

    try {
      const res = await postBusiness({
        name: form.name,
        description: form.description,
        problems_solved: form.problems_solved
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
        competitors: form.competitors
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        target_audience: form.target_audience,
        tone: form.tone,
        additional_context: form.additional_context,
      });
      setResult({ queries: res.queries, subreddits: res.subreddits });
      setStep(2);
    } catch (err: any) {
      setError(err.message || "Something went wrong");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthGuard>
    <div className="min-h-screen bg-background">
      <div className="mx-auto max-w-2xl px-4 py-12">
        {/* Header */}
        <div className="text-center mb-8">
          <h1 className="text-3xl font-bold tracking-tight">
            Reddit Intent Engine
          </h1>
          <p className="text-muted-foreground mt-2">
            Find high-intent Reddit posts and draft helpful comments for your
            business.
          </p>
        </div>

        {/* Step indicator */}
        <div className="flex items-center justify-center gap-4 mb-10">
          <div
            className={`flex items-center gap-2 ${step === 1 ? "text-foreground" : "text-muted-foreground"}`}
          >
            <div
              className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold ${
                step === 1
                  ? "bg-primary text-primary-foreground"
                  : "bg-muted text-muted-foreground"
              }`}
            >
              {step > 1 ? <CheckCircle2 className="h-4 w-4" /> : "1"}
            </div>
            <span className="text-sm font-medium hidden sm:inline">
              Describe Business
            </span>
          </div>
          <div className="w-12 h-px bg-border" />
          <div
            className={`flex items-center gap-2 ${step === 2 ? "text-foreground" : "text-muted-foreground"}`}
          >
            <div
              className={`w-8 h-8 rounded-full flex items-center justify-center text-sm font-bold ${
                step === 2
                  ? "bg-primary text-primary-foreground"
                  : "bg-muted text-muted-foreground"
              }`}
            >
              2
            </div>
            <span className="text-sm font-medium hidden sm:inline">
              Review Strategy
            </span>
          </div>
        </div>

        {/* Step 1: Business Form */}
        {step === 1 && (
          <div className="space-y-6">
            {/* URL auto-fill */}
            <Card className="border-dashed">
              <CardContent className="p-5">
                <div className="flex items-center gap-2 mb-3">
                  <Globe className="h-4 w-4 text-muted-foreground" />
                  <span className="text-sm font-medium">
                    Auto-fill from website
                  </span>
                </div>
                <div className="flex gap-2">
                  <Input
                    placeholder="https://your-website.com"
                    value={urlInput}
                    onChange={(e) => setUrlInput(e.target.value)}
                    disabled={scraping}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        handleScrape();
                      }
                    }}
                  />
                  <Button
                    variant="secondary"
                    onClick={handleScrape}
                    disabled={scraping || !urlInput.trim()}
                  >
                    {scraping ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      "Analyze"
                    )}
                  </Button>
                </div>
                {scrapeError && (
                  <p className="text-xs text-destructive mt-2">{scrapeError}</p>
                )}
                {scraped && (
                  <div className="flex items-center gap-1.5 mt-2 text-xs text-green-400">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Fields auto-filled. Review and edit below.
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Divider */}
            <div className="relative">
              <div className="absolute inset-0 flex items-center">
                <div className="w-full border-t" />
              </div>
              <div className="relative flex justify-center text-xs">
                <span className="bg-background px-3 text-muted-foreground">
                  or fill in manually
                </span>
              </div>
            </div>

            {/* Form */}
            <form onSubmit={handleSubmit} className="space-y-5">
              <div className="space-y-2">
                <Label htmlFor="name">Product / Business Name</Label>
                <Input
                  id="name"
                  placeholder="e.g. ZenMind"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  required
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="description">
                  What does it do? (1-2 sentences)
                </Label>
                <Textarea
                  id="description"
                  placeholder="e.g. AI-powered meditation app that creates personalized guided meditations"
                  value={form.description}
                  onChange={(e) =>
                    setForm({ ...form, description: e.target.value })
                  }
                  required
                  rows={3}
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="problems">
                  Problems it solves (one per line)
                </Label>
                <Textarea
                  id="problems"
                  placeholder={
                    "Generic meditation apps don't feel personal\nPeople can't stick with meditation\nBeginners feel overwhelmed"
                  }
                  value={form.problems_solved}
                  onChange={(e) =>
                    setForm({ ...form, problems_solved: e.target.value })
                  }
                  rows={4}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label htmlFor="competitors">
                    Competitors (comma-separated)
                  </Label>
                  <Input
                    id="competitors"
                    placeholder="e.g. Headspace, Calm"
                    value={form.competitors}
                    onChange={(e) =>
                      setForm({ ...form, competitors: e.target.value })
                    }
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="tone">Comment Tone</Label>
                  <Input
                    id="tone"
                    value={form.tone}
                    onChange={(e) => setForm({ ...form, tone: e.target.value })}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <Label htmlFor="audience">Target Audience</Label>
                <Input
                  id="audience"
                  placeholder="e.g. Stressed professionals (25-45) who want to meditate"
                  value={form.target_audience}
                  onChange={(e) =>
                    setForm({ ...form, target_audience: e.target.value })
                  }
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="context">Additional Context (optional)</Label>
                <Textarea
                  id="context"
                  placeholder="Anything else the AI should know when drafting comments..."
                  value={form.additional_context}
                  onChange={(e) =>
                    setForm({ ...form, additional_context: e.target.value })
                  }
                  rows={2}
                />
              </div>

              {/* Reddit username (for comment tracking) */}
              <Card className="border-dashed">
                <CardContent className="p-5">
                  <div className="flex items-center gap-2 mb-1">
                    <MessageSquare className="h-4 w-4 text-muted-foreground" />
                    <span className="text-sm font-medium">
                      Reddit Username (optional)
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground mb-3">
                    Used to track your posted comment engagement (upvotes, replies).
                  </p>
                  <div className="flex gap-2">
                    <Input
                      placeholder="your_reddit_username"
                      value={redditUsername}
                      onChange={(e) => setRedditUsername(e.target.value)}
                      disabled={savingUsername}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          handleSaveUsername();
                        }
                      }}
                    />
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={handleSaveUsername}
                      disabled={savingUsername || !redditUsername.trim()}
                    >
                      {savingUsername ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : usernameSaved ? (
                        <CheckCircle2 className="h-4 w-4 text-green-400" />
                      ) : (
                        "Save"
                      )}
                    </Button>
                  </div>
                </CardContent>
              </Card>

              {error && <p className="text-sm text-destructive">{error}</p>}

              <Button
                type="submit"
                className="w-full gap-2"
                size="lg"
                disabled={loading}
              >
                {loading ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Generating strategy...
                  </>
                ) : (
                  <>
                    Start Engine
                    <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </Button>

              {loading && (
                <p className="text-center text-sm text-muted-foreground">
                  This takes ~30 seconds. Generating search queries and
                  discovering subreddits...
                </p>
              )}
            </form>
          </div>
        )}

        {/* Step 2: Review Strategy */}
        {step === 2 && result && (
          <div className="space-y-6">
            <div className="text-center space-y-2">
              <div className="inline-flex items-center gap-2 text-green-400">
                <Sparkles className="h-5 w-5" />
                <span className="text-sm font-medium">Engine configured</span>
              </div>
              <h2 className="text-2xl font-bold">Strategy Generated</h2>
              <p className="text-muted-foreground">
                Your intent engine is ready. Here&apos;s what it will monitor:
              </p>
            </div>

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">
                  Search Queries ({result.queries.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {result.queries.map((q) => (
                  <Badge key={q} variant="secondary">
                    {q}
                  </Badge>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">
                  Subreddits ({result.subreddits.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {result.subreddits.map((s) => (
                  <Badge key={s} variant="outline">
                    r/{s}
                  </Badge>
                ))}
              </CardContent>
            </Card>

            <div className="flex gap-3">
              <Button
                className="flex-1 gap-2"
                size="lg"
                onClick={() => router.push("/leads")}
              >
                Go to Dashboard
                <ArrowRight className="h-4 w-4" />
              </Button>
              <Button
                variant="ghost"
                size="lg"
                onClick={() => setStep(1)}
                className="gap-2"
              >
                <RotateCcw className="h-4 w-4" />
                Reconfigure
              </Button>
            </div>
          </div>
        )}
      </div>
    </div>
    </AuthGuard>
  );
}
