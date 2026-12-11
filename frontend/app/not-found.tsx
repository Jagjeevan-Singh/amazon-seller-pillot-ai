import Link from "next/link";

export default function NotFound() {
  return <section className="page-content"><div className="panel state-panel">
    <h1>Page unavailable</h1><p>This route is outside the SellerPilot workspace.</p>
    <Link className="button button-primary" href="/">Go to homepage</Link>
  </div></section>;
}
