export interface Lead {
  id: string;
  post_id: string;
  post_url: string;
  post_title: string;
  post_content: string;
  subreddit: string;
  author: string;
  reddit_score: number;
  created_utc: number;
  num_comments: number;
  intent_score: number;
  intent_type: string;
  intent_reasoning: string;
  matched_problems: string[];
  draft_comment: string;
  warmup_comment: string;
  status: string;
  found_at: string;
  found_by_query: string;
  monitor_run_id: string;
  posted_comment_id: string;
  comment_score: number;
  comment_replies: number;
  comment_tracked_at: string;
  is_gold: boolean;
}

export interface LeadStats {
  total: number;
  new: number;
  approved: number;
  dismissed: number;
  avg_intent_score: number;
  top_subreddits: { name: string; count: number }[];
}

export interface MonitorRun {
  id: string;
  started_at: string;
  completed_at: string | null;
  status: string;
  queries_used: string[];
  subreddits_scanned: string[];
  posts_scanned: number;
  new_posts_found: number;
  leads_found: number;
  error_message: string | null;
}

export interface BusinessContext {
  name: string;
  description: string;
  problems_solved: string[];
  competitors: string[];
  target_audience: string;
  tone: string;
  additional_context: string;
}

export interface WarmupResponse {
  context_path: string;
  strategy_path: string;
  queries_count: number;
  subreddits_count: number;
  queries: string[];
  subreddits: string[];
}

export interface SchedulerStatus {
  running: boolean;
  is_run_active: boolean;
  next_run_time: string | null;
}

export interface ScrapeResult {
  name: string;
  description: string;
  problems_solved: string[];
  competitors: string[];
  target_audience: string;
  source_url: string;
}

export interface QueryInfo {
  query: string;
  tier: string;
  score: number;
  source: string;
  times_run: number;
  total_leads_found: number;
  avg_intent_score: number;
  last_run_at: string | null;
}

export interface SubredditInfo {
  name: string;
  tier: string;
  score: number;
  source: string;
  times_scanned: number;
  total_leads_found: number;
  avg_intent_score: number;
  lead_density: number;
  last_scanned_at: string | null;
}

export interface StrategyData {
  total_runs: number;
  last_evolution_at: string | null;
  queries: QueryInfo[];
  subreddits: SubredditInfo[];
}
