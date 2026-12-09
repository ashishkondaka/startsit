import { redirect } from "next/navigation";

async function lookUp(formData: FormData) {
  "use server";
  const name = String(formData.get("username") ?? "").trim().replace(/^@/, "");
  if (name) redirect(`/u/${encodeURIComponent(name.toLowerCase())}`);
}

export default function Home() {
  return (
    <main>
      <section className="hero">
        <h1>Who&rsquo;s starting Sunday?</h1>
        <p>
          Enter your Sleeper username to see the best lineup for this week in each of your leagues, and which free
          agents would raise your projected score.
        </p>
        <form action={lookUp} className="lookup">
          <label htmlFor="username" className="small" style={{ flexBasis: "100%" }}>Sleeper username</label>
          <input id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} placeholder="Enter your Sleeper username" required />
          <button className="btn" type="submit">See my lineup</button>
        </form>
      </section>
      <section className="facts" aria-label="How recommendations work">
        <div>
          <h3>Your league&rsquo;s scoring</h3>
          <p>Projections are rescored with each league&rsquo;s own settings, so half-PPR and custom kicker rules count.</p>
        </div>
        <div>
          <h3>A second opinion</h3>
          <p>A model trained on seven seasons of NFL results rates each player&rsquo;s chance of a starter-level week.</p>
        </div>
        <div>
          <h3>Pickups that move the number</h3>
          <p>Free agents only show up if adding them raises this week&rsquo;s best projected lineup.</p>
        </div>
      </section>
    </main>
  );
}
