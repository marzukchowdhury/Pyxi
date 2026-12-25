/**
 * One surface's own safety net. Anything thrown while React draws, uncaught, unmounts the whole
 * page: a drawing that failed (seen 24 December) took the notch, the cards and Stop with it,
 * and Pyxi was simply gone. Here only the surface that failed goes. It gets a fresh start when
 * `again` changes: a new thing to draw, or the next question.
 */
import { Component, type ReactNode } from "react";

interface Props {
  name: string;
  again?: unknown;
  /** Lets go of whatever could not be drawn. */
  onError?: () => void;
  children: ReactNode;
}

export class Safe extends Component<Props, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  componentDidCatch(error: unknown) {
    console.error(`${this.props.name} could not be drawn`, error);
    this.props.onError?.();
  }
  componentDidUpdate(before: Props) {
    if (this.state.broken && before.again !== this.props.again) this.setState({ broken: false });
  }
  render() {
    return this.state.broken ? null : this.props.children;
  }
}
