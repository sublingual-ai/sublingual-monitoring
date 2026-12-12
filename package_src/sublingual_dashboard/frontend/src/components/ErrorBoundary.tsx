import { Component, ErrorInfo, ReactNode } from 'react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

interface Props {
    children: ReactNode;
    title?: string;
    description?: string;
    resetKey?: object;
}

interface State {
    hasError: boolean;
    resetKey?: object;
}

class ErrorBoundary extends Component<Props, State> {
    public state: State = {
        hasError: false,
        resetKey: this.props.resetKey,
    };

    public static getDerivedStateFromProps({ resetKey }: Props, state: State): State | null {
        if (resetKey === state.resetKey) return null;
        return { hasError: false, resetKey };
    }

    public static getDerivedStateFromError(): Pick<State, 'hasError'> {
        return { hasError: true };
    }

    public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
        console.error('Error Boundary caught an error:', error, errorInfo);
    }

    public render() {
        if (this.state.hasError) {
            const {
                title = 'Could not display this content',
                description = 'Try reloading the page.',
            } = this.props;
            return (
                <Alert variant="destructive">
                    <AlertTitle>{title}</AlertTitle>
                    <AlertDescription>{description}</AlertDescription>
                </Alert>
            );
        }

        return this.props.children;
    }
}

export default ErrorBoundary;
