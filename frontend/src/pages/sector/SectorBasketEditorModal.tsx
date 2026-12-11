import React, { useState } from 'react';
import { AutoComplete, Button, Divider, Input, Modal, Popconfirm, Select, Space, Tag, Typography, message } from 'antd';
import { DeleteOutlined, PlusOutlined, UndoOutlined } from '@ant-design/icons';
import { apiFetch } from '../../api';

const { Text } = Typography;

interface SectorBasketEditorModalProps {
  open: boolean;
  onClose: () => void;
  presetGroups: any[];
  activeGroupId: string;
  onSaved: (groups: any[], nextGroupId: string) => void;
}

const PALETTE = ['#dc2626', '#2563eb', '#d97706'];

export const SectorBasketEditorModal: React.FC<SectorBasketEditorModalProps> = ({
  open,
  onClose,
  presetGroups,
  activeGroupId,
  onSaved,
}) => {
  const [groups, setGroups] = useState<any[]>(() => JSON.parse(JSON.stringify(presetGroups || [])));
  const [editGroupId, setEditGroupId] = useState<string>(activeGroupId);
  const [searchOpts, setSearchOpts] = useState<Array<{ value: string; label: string }>>([]);
  const [searchInputMap, setSearchInputMap] = useState<Record<number, string>>({});
  const [saving, setSaving] = useState<boolean>(false);

  React.useEffect(() => {
    if (open) {
      setGroups(JSON.parse(JSON.stringify(presetGroups || [])));
      setEditGroupId(activeGroupId);
    }
  }, [open, presetGroups, activeGroupId]);

  const currentGroup = groups.find((g) => g.id === editGroupId) || groups[0];

  const updateCurrentGroup = (updater: (g: any) => any) => {
    if (!currentGroup) return;
    setGroups((prev) => prev.map((g) => (g.id === currentGroup.id ? updater({ ...g }) : g)));
  };

  const handleSearchStocks = async (q: string) => {
    const kw = (q || '').trim();
    if (!kw) {
      setSearchOpts([]);
      return;
    }
    try {
      const res = await apiFetch(`/api/sector-lens/search-stocks?q=${encodeURIComponent(kw)}&limit=12`);
      setSearchOpts(
        (res.items || []).map((it: any) => ({
          value: it.code,
          label: `${it.code} ${it.name} (${it.board_type || ''})`,
        })),
      );
    } catch {
      setSearchOpts([]);
    }
  };

  const addCodeToBasket = (bIdx: number, rawCode: string) => {
    const m = String(rawCode || '').match(/\d{6}/);
    if (!m) return;
    const code = m[0];
    updateCurrentGroup((g) => {
      const bs = [...(g.baskets || [])];
      const curCodes: string[] = bs[bIdx]?.codes || [];
      if (!curCodes.includes(code)) {
        bs[bIdx] = { ...bs[bIdx], dynamic_source: '', codes: [...curCodes, code].slice(0, 20) };
      }
      return { ...g, baskets: bs };
    });
    setSearchInputMap((prev) => ({ ...prev, [bIdx]: '' }));
  };

  const removeCodeFromBasket = (bIdx: number, code: string) => {
    updateCurrentGroup((g) => {
      const bs = [...(g.baskets || [])];
      bs[bIdx] = { ...bs[bIdx], codes: (bs[bIdx].codes || []).filter((c: string) => c !== code) };
      return { ...g, baskets: bs };
    });
  };

  const handleAddGroup = () => {
    const newId = `custom_${Date.now().toString().slice(-5)}`;
    const newG = {
      id: newId,
      name: '新建自定义主题 PK',
      subtitle: '自定义跨行业股票篮子横向对比',
      baskets: [
        { key: 'b_1', name: '主题篮子 A', color: PALETTE[0], desc: '', codes: ['600519', '000858'] },
        { key: 'b_2', name: '主题篮子 B', color: PALETTE[1], desc: '', codes: ['300750', '002594'] },
      ],
    };
    setGroups((prev) => [...prev, newG]);
    setEditGroupId(newId);
  };

  const handleSaveAll = async () => {
    setSaving(true);
    try {
      const res = await apiFetch('/api/sector-lens/presets', {
        method: 'PUT',
        body: JSON.stringify({ groups }),
      });
      message.success('已永久保存主题篮子配置');
      onSaved(res.preset_groups || groups, currentGroup?.id || activeGroupId);
      onClose();
    } catch (e: any) {
      message.error(e.message || '保存主题篮子失败');
    } finally {
      setSaving(false);
    }
  };

  const handleResetDefaults = async () => {
    setSaving(true);
    try {
      const res = await apiFetch('/api/sector-lens/presets/reset', { method: 'POST' });
      const fresh = res.preset_groups || [];
      message.success('已恢复默认 3 组主题对比篮子');
      onSaved(fresh, fresh[0]?.id || 'tech_chains');
      onClose();
    } catch (e: any) {
      message.error(e.message || '恢复默认失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      onOk={handleSaveAll}
      confirmLoading={saving}
      okText="保存并立即对比"
      cancelText="取消"
      width={760}
      title="⚙️ 自定义/管理主题对比篮子（支持 2~3 方同屏 PK，持久化保存）"
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <Space>
          <Text type="secondary">选择对比组：</Text>
          <Select
            value={currentGroup?.id}
            onChange={setEditGroupId}
            style={{ width: 320 }}
            options={groups.map((g) => ({ value: g.id, label: g.name }))}
          />
          <Button size="small" icon={<PlusOutlined />} onClick={handleAddGroup}>
            新建对比组
          </Button>
        </Space>
        <Popconfirm title="确认恢复系统预置的 3 组默认篮子吗？" onConfirm={handleResetDefaults}>
          <Button size="small" icon={<UndoOutlined />}>恢复默认预置</Button>
        </Popconfirm>
      </div>

      {currentGroup && (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Space style={{ width: '100%' }}>
            <Input
              addonBefore="对比组名称"
              value={currentGroup.name}
              onChange={(e) => updateCurrentGroup((g) => ({ ...g, name: e.target.value }))}
              style={{ width: 360 }}
            />
            <Input
              addonBefore="副标题"
              value={currentGroup.subtitle}
              onChange={(e) => updateCurrentGroup((g) => ({ ...g, subtitle: e.target.value }))}
              style={{ width: 340 }}
            />
          </Space>

          {(currentGroup.baskets || []).map((b: any, idx: number) => (
            <div
              key={b.key || idx}
              style={{
                border: '1px solid #e2e8f0',
                borderLeft: `4px solid ${b.color || PALETTE[idx % 3]}`,
                borderRadius: 8,
                padding: '10px 12px',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 8 }}>
                <Space>
                  <Input
                    size="small"
                    addonBefore={`篮子 ${idx + 1}`}
                    value={b.name}
                    onChange={(e) =>
                      updateCurrentGroup((g) => {
                        const bs = [...g.baskets];
                        bs[idx] = { ...bs[idx], name: e.target.value };
                        return { ...g, baskets: bs };
                      })
                    }
                    style={{ width: 210 }}
                  />
                  <Input
                    size="small"
                    placeholder="备注说明（可选）"
                    value={b.desc}
                    onChange={(e) =>
                      updateCurrentGroup((g) => {
                        const bs = [...g.baskets];
                        bs[idx] = { ...bs[idx], desc: e.target.value };
                        return { ...g, baskets: bs };
                      })
                    }
                    style={{ width: 240 }}
                  />
                </Space>
                {(currentGroup.baskets || []).length > 2 && (
                  <Button
                    size="small"
                    danger
                    type="text"
                    icon={<DeleteOutlined />}
                    onClick={() =>
                      updateCurrentGroup((g) => ({
                        ...g,
                        baskets: g.baskets.filter((_: any, i: number) => i !== idx),
                      }))
                    }
                  >
                    移除此篮子
                  </Button>
                )}
              </div>

              <div style={{ marginBottom: 8 }}>
                {b.dynamic_source === 'hot_top10' && (!b.codes || b.codes.length === 0) ? (
                  <Tag color="volcano">🔥 当前动态联动「多平台实时热股交集 TOP8」（添加股票后可转为固定篮子）</Tag>
                ) : (
                  (b.codes || []).map((c: string) => (
                    <Tag key={c} closable onClose={() => removeCodeFromBasket(idx, c)} style={{ marginBottom: 4 }}>
                      {c}
                    </Tag>
                  ))
                )}
              </div>

              <Space>
                <AutoComplete
                  size="small"
                  style={{ width: 280 }}
                  options={searchOpts}
                  value={searchInputMap[idx] || ''}
                  onSearch={handleSearchStocks}
                  onChange={(v) => setSearchInputMap((prev) => ({ ...prev, [idx]: v }))}
                  onSelect={(val) => addCodeToBasket(idx, val)}
                  placeholder="搜代码 / 名称 / 拼音首字母添加股票"
                />
                <Input
                  size="small"
                  style={{ width: 260 }}
                  placeholder="或批量粘贴6位代码（回车添加）"
                  onPressEnter={(e) => {
                    const codes = (e.currentTarget.value || '').match(/\d{6}/g) || [];
                    codes.forEach((c) => addCodeToBasket(idx, c));
                    e.currentTarget.value = '';
                  }}
                />
              </Space>
            </div>
          ))}

          {(currentGroup.baskets || []).length < 3 && (
            <Button
              size="small"
              type="dashed"
              block
              icon={<PlusOutlined />}
              onClick={() =>
                updateCurrentGroup((g) => ({
                  ...g,
                  baskets: [
                    ...g.baskets,
                    {
                      key: `b_${g.baskets.length + 1}`,
                      name: `主题篮子 ${g.baskets.length + 1}`,
                      color: PALETTE[g.baskets.length % 3],
                      desc: '',
                      codes: ['600900', '601088'],
                    },
                  ],
                }))
              }
            >
              添加第 3 个对比篮子（三方同屏 PK）
            </Button>
          )}
          <Divider style={{ margin: '4px 0' }} />
        </Space>
      )}
    </Modal>
  );
};
