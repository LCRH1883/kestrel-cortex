import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { api } from "@caseorg/api-client/api";

/** Read a file's text again after it failed. */
export function useRetryJob() {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  return useMutation({
    mutationFn: (id: number) => api(`processing-jobs/${id}/retry`, { method: "POST" }),
    onSuccess: () => {
      message.success("Queued again");
      queryClient.invalidateQueries({ queryKey: ["processing-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    },
    onError: (e: Error) => message.error(e.message),
  });
}
