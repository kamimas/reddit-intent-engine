"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { getBusiness, isAuthenticated } from "@/lib/api";

export default function Home() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!isAuthenticated()) {
      router.replace("/login");
      return;
    }
    getBusiness()
      .then(() => router.replace("/leads"))
      .catch(() => router.replace("/setup"))
      .finally(() => setLoading(false));
  }, [router]);

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-muted-foreground">Loading...</div>
      </div>
    );
  }

  return null;
}
