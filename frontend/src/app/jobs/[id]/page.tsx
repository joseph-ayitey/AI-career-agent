import { Suspense } from "react";

import { Loading } from "@/components/loading";

import { JobDetailView } from "./job-detail";

export default function JobPage({ params }: PageProps<"/jobs/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      <JobDetailView params={params} />
    </Suspense>
  );
}
