/**
 * A routine as the person would say it. Its task is written for Pyxi to read later ("Tell the
 * user the weather"), and that is how the list showed it (live, 24 December).
 */
export function toMe(task: string): string {
  return task.replace(/\b(?:the|this) user['\u2019]s\b/gi, "my").replace(/\b(?:the|this) user\b(?! (?:name|account|interface|guide|manual|list|group|id)s?\b)/gi, "me");
}
