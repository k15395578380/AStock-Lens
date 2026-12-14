import React from 'react';
import { Button, Card, Result, Space } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';

interface Props {
  pageLabel: string;
  onRetry?: () => void;
  children: React.ReactNode;
}

interface State {
  hasError: boolean;
  errorMsg: string;
  isChunkError: boolean;
}

export class PageErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, errorMsg: '', isChunkError: false };
  }

  static getDerivedStateFromError(error: Error): State {
    const msg = String(error?.message || error || '未知渲染错误');
    const isChunk =
      /ChunkLoadError|Loading chunk|Failed to fetch dynamically imported module|Importing a module script failed/i.test(
        msg
      );
    return {
      hasError: true,
      errorMsg: msg,
      isChunkError: isChunk,
    };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error(`[PageErrorBoundary:${this.props.pageLabel}]`, error, info.componentStack);
  }

  private handleRetry = () => {
    this.setState({ hasError: false, errorMsg: '', isChunkError: false });
    this.props.onRetry?.();
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <Card style={{ marginTop: 12 }}>
        <Result
          status={this.state.isChunkError ? 'warning' : 'error'}
          title={
            this.state.isChunkError
              ? `「${this.props.pageLabel}」模块加载中断`
              : `「${this.props.pageLabel}」页面渲染异常`
          }
          subTitle={
            this.state.isChunkError
              ? '网络连接短暂波动或前端资源版本已更新，其他页面不受影响，可点击下方按钮重试。'
              : this.state.errorMsg
          }
          extra={
            <Space>
              <Button type="primary" icon={<ReloadOutlined />} onClick={this.handleRetry}>
                重新加载本页
              </Button>
              <Button onClick={() => window.location.reload()}>刷新整个工作台</Button>
            </Space>
          }
        />
      </Card>
    );
  }
}
