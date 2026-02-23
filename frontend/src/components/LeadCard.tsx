"use client";

import { useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { updateLeadStatus, updateLead, refineComment } from "@/lib/api";
import { Input } from "@/components/ui/input";
import type { Lead } from "@/lib/types";
import {
  Copy,
  Check,
  ExternalLink,
  ThumbsUp,
  X,
  ChevronDown,
  ChevronUp,
  Pencil,
  Save,
  MessageSquare,
  Clock,
  MessageCircle,
  Sparkles,
  Loader2,
  Trophy,
  ArrowUp,
} from "lucide-react";

const intentColors: Record<string, string> = {
  explicit_ask: "bg-green-500/20 text-green-400 border-green-500/30",
  problem_expression: "bg-yellow-500/20 text-yellow-400 border-yellow-500/30",
  competitor_dissatisfaction:
    "bg-orange-500/20 text-orange-400 border-orange-500/30",
  general_discussion: "bg-blue-500/20 text-blue-400 border-blue-500/30",
};

function scoreColor(score: number) {
  if (score >= 0.8) return { bg: "bg-green-500/15", text: "text-green-400", border: "border-l-green-500" };
  if (score >= 0.6) return { bg: "bg-yellow-500/15", text: "text-yellow-400", border: "border-l-yellow-500" };
  return { bg: "bg-muted/50", text: "text-muted-foreground", border: "border-l-muted-foreground/30" };
}

function timeAgo(isoStr: string) {
  const diff = Date.now() - new Date(isoStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

export function LeadCard({
  lead,
  onStatusChange,
}: {
  lead: Lead;
  onStatusChange?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [showComment, setShowComment] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editedComment, setEditedComment] = useState(lead.draft_comment);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [refining, setRefining] = useState(false);
  const [currentDraft, setCurrentDraft] = useState(lead.draft_comment);
  const [currentWarmup, setCurrentWarmup] = useState(lead.warmup_comment || "");
  const [commentTab, setCommentTab] = useState<"promo" | "warmup">("warmup");

  const colors = scoreColor(lead.intent_score);

  const activeComment = commentTab === "promo" ? currentDraft : currentWarmup;

  const copyDraft = async () => {
    const text = editing ? editedComment : activeComment;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const setStatus = async (status: string) => {
    setUpdating(true);
    try {
      await updateLeadStatus(lead.id, status);
      onStatusChange?.();
    } finally {
      setUpdating(false);
    }
  };

  const handleSaveComment = async () => {
    setSaving(true);
    try {
      if (commentTab === "promo") {
        await updateLead(lead.id, { draft_comment: editedComment });
        lead.draft_comment = editedComment;
        setCurrentDraft(editedComment);
      } else {
        await updateLead(lead.id, { warmup_comment: editedComment });
        lead.warmup_comment = editedComment;
        setCurrentWarmup(editedComment);
      }
      setEditing(false);
    } finally {
      setSaving(false);
    }
  };

  const handleRefine = async () => {
    if (!feedback.trim()) return;
    setRefining(true);
    try {
      const res = await refineComment(lead.id, feedback.trim());
      setCurrentDraft(res.draft_comment);
      lead.draft_comment = res.draft_comment;
      setEditedComment(res.draft_comment);
      setFeedback("");
    } finally {
      setRefining(false);
    }
  };

  const handleApproveCopy = async () => {
    await navigator.clipboard.writeText(activeComment);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
    setUpdating(true);
    try {
      await updateLeadStatus(lead.id, "approved");
      onStatusChange?.();
    } finally {
      setUpdating(false);
    }
  };

  return (
    <Card
      className={`transition-colors hover:border-muted-foreground/30 border-l-4 ${colors.border}`}
    >
      <CardContent className="p-0">
        <div className="flex">
          {/* Score column */}
          <div
            className={`flex flex-col items-center justify-center px-4 py-4 ${colors.bg} min-w-[72px]`}
          >
            <span className={`text-2xl font-bold ${colors.text}`}>
              {(lead.intent_score * 100).toFixed(0)}
            </span>
            <span className="text-[10px] text-muted-foreground uppercase tracking-wider mt-0.5">
              intent
            </span>
          </div>

          {/* Content column */}
          <div className="flex-1 p-4 space-y-2.5 min-w-0">
            {/* Title + meta */}
            <div>
              <a
                href={lead.post_url}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-sm hover:underline line-clamp-2 leading-snug"
              >
                {lead.post_title}
              </a>
              <div className="flex items-center gap-1.5 mt-1.5 text-xs text-muted-foreground">
                <span className="font-medium">r/{lead.subreddit}</span>
                <span>&middot;</span>
                <Clock className="h-3 w-3" />
                <span>{timeAgo(lead.found_at)}</span>
                <span>&middot;</span>
                <MessageCircle className="h-3 w-3" />
                <span>{lead.num_comments}</span>
                {lead.reddit_score > 0 && (
                  <>
                    <span>&middot;</span>
                    <span>{lead.reddit_score} pts</span>
                  </>
                )}
              </div>
            </div>

            {/* Intent badges */}
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge
                variant="outline"
                className={`text-[11px] ${intentColors[lead.intent_type] || ""}`}
              >
                {lead.intent_type.replace(/_/g, " ")}
              </Badge>
              {lead.matched_problems.slice(0, 2).map((p) => (
                <Badge key={p} variant="secondary" className="text-[11px]">
                  {p}
                </Badge>
              ))}
            </div>

            {/* Reasoning */}
            <p className="text-xs text-muted-foreground line-clamp-2">
              {lead.intent_reasoning}
            </p>

            {/* Draft comment toggle */}
            {(lead.draft_comment || currentWarmup) && (
              <button
                onClick={() => setShowComment(!showComment)}
                className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
              >
                <MessageSquare className="h-3.5 w-3.5" />
                <span>{showComment ? "Hide" : "Show"} draft comments</span>
                {showComment ? (
                  <ChevronUp className="h-3 w-3" />
                ) : (
                  <ChevronDown className="h-3 w-3" />
                )}
              </button>
            )}

            {/* Expandable draft comments with tabs */}
            {showComment && (lead.draft_comment || currentWarmup) && (
              <div className="rounded-md bg-muted/50 p-3 space-y-2">
                {/* Tab switcher */}
                <div className="flex gap-1 mb-2">
                  <button
                    onClick={() => { setCommentTab("warmup"); setEditing(false); }}
                    className={`px-2.5 py-1 text-xs rounded-md transition-colors ${
                      commentTab === "warmup"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    Warmup
                  </button>
                  <button
                    onClick={() => { setCommentTab("promo"); setEditing(false); }}
                    className={`px-2.5 py-1 text-xs rounded-md transition-colors ${
                      commentTab === "promo"
                        ? "bg-background text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    Promotional
                  </button>
                </div>

                {/* Comment content */}
                {editing ? (
                  <>
                    <Textarea
                      value={editedComment}
                      onChange={(e) => setEditedComment(e.target.value)}
                      rows={5}
                      className="text-sm"
                    />
                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="default"
                        onClick={handleSaveComment}
                        disabled={saving}
                        className="gap-1.5"
                      >
                        <Save className="h-3.5 w-3.5" />
                        {saving ? "Saving..." : "Save"}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setEditing(false);
                          setEditedComment(commentTab === "promo" ? currentDraft : currentWarmup);
                        }}
                      >
                        Cancel
                      </Button>
                    </div>
                  </>
                ) : (
                  <>
                    {activeComment ? (
                      <p className="text-sm whitespace-pre-wrap">
                        {activeComment}
                      </p>
                    ) : (
                      <p className="text-sm text-muted-foreground italic">
                        No {commentTab === "promo" ? "promotional" : "warmup"} comment generated
                      </p>
                    )}
                    {activeComment && (
                      <>
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              setEditedComment(activeComment);
                              setEditing(true);
                            }}
                            className="gap-1.5 text-xs h-7"
                          >
                            <Pencil className="h-3 w-3" />
                            Edit
                          </Button>
                        </div>
                        {commentTab === "promo" && (
                          <div className="flex items-center gap-2 pt-1">
                            <Input
                              placeholder="What would you change?"
                              value={feedback}
                              onChange={(e) => setFeedback(e.target.value)}
                              onKeyDown={(e) => e.key === "Enter" && handleRefine()}
                              disabled={refining}
                              className="text-sm h-8"
                            />
                            <Button
                              size="sm"
                              onClick={handleRefine}
                              disabled={refining || !feedback.trim()}
                              className="gap-1.5 h-8 shrink-0"
                            >
                              {refining ? (
                                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              ) : (
                                <Sparkles className="h-3.5 w-3.5" />
                              )}
                              {refining ? "Refining..." : "Refine"}
                            </Button>
                          </div>
                        )}
                      </>
                    )}
                  </>
                )}
              </div>
            )}

            {/* Actions row */}
            <div className="flex items-center gap-1.5 pt-1">
              {activeComment && lead.status === "new" && (
                <Button
                  variant="default"
                  size="sm"
                  onClick={handleApproveCopy}
                  disabled={updating}
                  className="gap-1.5 h-8"
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : (
                    <ThumbsUp className="h-3.5 w-3.5" />
                  )}
                  {copied ? "Copied" : "Approve & Copy"}
                </Button>
              )}
              {activeComment && lead.status !== "new" && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={copyDraft}
                  className="gap-1.5 h-8"
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5 text-green-400" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  {copied ? "Copied" : "Copy"}
                </Button>
              )}
              <a
                href={lead.post_url}
                target="_blank"
                rel="noopener noreferrer"
              >
                <Button variant="outline" size="sm" className="gap-1.5 h-8">
                  <ExternalLink className="h-3.5 w-3.5" />
                  Open
                </Button>
              </a>

              <div className="flex-1" />

              {(lead.status === "new" || lead.status === "approved") && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setStatus("dismissed")}
                  disabled={updating}
                  className="gap-1.5 h-8 text-muted-foreground hover:text-foreground"
                >
                  <X className="h-3.5 w-3.5" />
                  Dismiss
                </Button>
              )}
              {lead.status !== "new" && (
                <>
                  <Badge
                    variant="outline"
                    className={`text-xs ${
                      lead.status === "approved"
                        ? "text-green-400 border-green-500/30"
                        : "text-muted-foreground"
                    }`}
                  >
                    {lead.status}
                  </Badge>
                  {lead.status === "approved" && lead.posted_comment_id && (
                    <Badge
                      variant="outline"
                      className="text-xs text-green-400 border-green-500/30 gap-1"
                    >
                      <ArrowUp className="h-3 w-3" />
                      {lead.comment_score} pts, {lead.comment_replies}{" "}
                      {lead.comment_replies === 1 ? "reply" : "replies"}
                    </Badge>
                  )}
                  {lead.status === "approved" &&
                    !lead.posted_comment_id &&
                    lead.comment_tracked_at && (
                      <Badge
                        variant="outline"
                        className="text-xs text-yellow-400 border-yellow-500/30 gap-1"
                      >
                        No comment found
                      </Badge>
                    )}
                  {lead.status === "approved" &&
                    !lead.posted_comment_id &&
                    !lead.comment_tracked_at && (
                      <Badge
                        variant="outline"
                        className="text-xs text-muted-foreground gap-1"
                      >
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Awaiting scan
                      </Badge>
                    )}
                  {lead.is_gold && (
                    <Badge
                      variant="outline"
                      className="text-xs text-yellow-400 border-yellow-500/30 gap-1"
                    >
                      <Trophy className="h-3 w-3" />
                      Gold
                    </Badge>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
