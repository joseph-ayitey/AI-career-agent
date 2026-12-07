import { Suspense } from "react";

import { Loading } from "@/components/loading";

import { PackView } from "./pack-view";

export default function ApplicationPage({ params }: PageProps<"/applications/[id]">) {
  return (
    <Suspense fallback={<Loading />}>
      <PackView params={params} />
    </Suspense>
  );
}
