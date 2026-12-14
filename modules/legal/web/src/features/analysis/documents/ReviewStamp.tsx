interface ReviewStampProps {
  reviewer?: string | null;
  at: string;
}

export function ReviewStamp({ reviewer, at }: ReviewStampProps) {
  return <small className="di-review-stamp">
    {reviewer ? <>Reviewed by <bdi>{reviewer}</bdi></> : "Reviewer unavailable"}
    {" · "}<time dateTime={at}>{new Date(at).toLocaleString()}</time>
  </small>;
}
