import { Link } from "@tanstack/react-router";
import { ArrowRight, Sparkles } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function PlannedModulePage({
  title,
  subtitle,
  highlights,
}: {
  title: string;
  subtitle: string;
  highlights: string[];
}) {
  return (
    <div className="space-y-6">
      <div>
        <div className="mb-2 flex items-center gap-2">
          <Badge
            variant="outline"
            className="rounded-full border-primary/25 bg-primary/5 text-[10px] text-primary"
          >
            <Sparkles className="mr-1 size-3" />
            Planned Module
          </Badge>
        </div>
        <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1.5 max-w-2xl text-sm text-muted-foreground">{subtitle}</p>
      </div>

      <Card className="max-w-3xl rounded-2xl border-border shadow-xs">
        <CardHeader>
          <CardTitle className="text-base">Roadmap scope</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <ul className="space-y-2 text-sm text-muted-foreground">
            {highlights.map((item) => (
              <li key={item} className="flex items-start gap-2">
                <span className="mt-2 size-1.5 shrink-0 rounded-full bg-primary" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2 pt-2">
            <Button asChild size="sm">
              <Link to="/inventory">
                Open Inventory Explorer <ArrowRight className="size-3.5" />
              </Link>
            </Button>
            <Button asChild variant="outline" size="sm">
              <Link to="/inventory-update">Open Inventory Update</Link>
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
