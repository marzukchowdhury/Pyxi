/**
 * The model built with the 3D taste, kept on this PC (shared/tastes.ts): it is theirs, so it
 * has a place to live. "Show it" puts it back on the screen, as it was built. Nothing is shown
 * to someone who has not built one, or who is on Pro or Max (their models are not a taste).
 */
import { useAccount } from "../shared/account";
import { tasting } from "../shared/features";
import { Cube } from "../shared/icons";
import { canShowModel, showModel, useTastes } from "../shared/tastes";

export function KeptModel() {
  const account = useAccount((s) => s.account);
  const model = useTastes((s) => s.model);
  if (!model || !tasting(account)) return null;
  const parts = model.spec.parts.length;
  return (
    <div className="tn-kept">
      <div className="tn-kept-art"><Cube /></div>
      <div className="tn-kept-text">
        <b>{model.spec.title}</b>
        <span>Yours. I built it for you{parts > 1 ? `, in ${parts} parts` : ""}, and it stays on this PC.</span>
      </div>
      {canShowModel() && <button type="button" className="ghost" onClick={showModel}>Show it</button>}
    </div>
  );
}
