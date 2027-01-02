import { Component, type ReactNode } from "react";
import { Button, Message } from "./ui";

/** Keeps the menu and any open window if one page can't be shown, instead of a blank screen. */
export class PageGuard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div role="alert"><Message title="This page couldn't be shown">A change that is running carries on.
      <span className="mt-3 block"><Button onClick={() => this.setState({ failed: false })}>Try again</Button></span></Message></div> : this.props.children;
  }
}
