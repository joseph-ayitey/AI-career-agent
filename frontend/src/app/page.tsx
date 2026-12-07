import Link from "next/link";

export default function Home() {
  return (
    <>
      <h1>Apply to fewer, better-matched jobs</h1>
      <p className="muted">
        The agent finds and ranks jobs for you and helps you prepare tailored applications. You stay in
        control: nothing is sent on your behalf.
      </p>
      <div className="actions">
        <Link className="button" href="/signup">
          Create an account
        </Link>
        <Link className="button secondary" href="/login">
          Sign in
        </Link>
      </div>
    </>
  );
}
