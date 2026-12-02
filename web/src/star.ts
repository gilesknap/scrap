// A topic's star: the owner's mark on the topics that matter, which keeps them at the top of
// the Topics screen's Active sort. A field of the topic (PATCH starred), a revision that revert
// undoes, as the public flag is; Claude sets it over MCP (edit_meta). Shared by the Topics
// screen's rows and a topic page's Star chip; kept out of the app shell.
import { api, type Page } from "./api";
import { toast } from "./ui";
import "./star.css";
import { why } from "./why";

/** What a star is for, the tooltip of each star control. */
export const STAR_TIP = "Star to keep at the top of Topics (Active sort)";

/** A five-point star, outlined; filled by CSS (.on) once starred. */
export function starIcon(): SVGSVGElement {
  const t = document.createElement("template");
  t.innerHTML =
    '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l2.6 5.3 5.9.9-4.25 4.1 1 5.8L12 16.9l-5.25 2.7 1-5.8L3.5 9.7l5.9-.9z"/></svg>';
  return t.content.firstChild as SVGSVGElement;
}

/** Star a topic or take its star off, then show it (the topic page as it is then); a toast
 * says so, with Undo (none on the Undo's own). A failure says why, and changes nothing. */
export async function setStar(
  id: string,
  title: string,
  on: boolean,
  show: (p: Page) => void,
  undo = true,
): Promise<void> {
  let p: Page;
  try {
    p = await api<Page>(`pages/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ starred: on }),
    });
  } catch (e) {
    return toast(`${on ? "Not starred" : "Still starred"}: ${why(e)}`);
  }
  show(p);
  const said = `${on ? "Starred" : "Unstarred"}: ${title}`;
  if (undo) toast(said, "Undo", () => void setStar(id, title, !on, show, false), 6000);
  else toast(said);
}
