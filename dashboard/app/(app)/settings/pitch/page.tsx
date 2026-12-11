import { PitchForm } from "@/components/settings-forms";
import { pitch, readSettings } from "@/lib/settings";

export const dynamic = "force-dynamic";

export default async function PitchPage() {
  const settings = await readSettings();
  const p = pitch(settings);
  const saved = settings?.rows.get("outreach");
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>The pitch</h2>
          <p>
            What every email draft is built from. Changes apply to drafts written from now on; existing drafts keep their
            wording.
          </p>
        </div>
      </div>
      <div className="card-body">
        {p ? (
          <>
            <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
              {saved?.updated_by === "worker" ? (
                <>Copied from the config file the worker shipped with. Edits here replace it.</>
              ) : saved ? (
                <>
                  Last changed by {saved.updated_by} on{" "}
                  {new Date(saved.updated_at).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}.
                </>
              ) : null}
            </p>
            <PitchForm pitch={p} />
          </>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            Not available yet. The worker copies the current pitch here on its next run, within about 5 minutes of the
            update going live.
          </p>
        )}
      </div>
    </section>
  );
}
