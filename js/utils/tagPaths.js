/** CSV 分类路径是原始名称的数组；[] 表示根，不用名称或分隔符猜测路径。 */
export function tagError(code) {
    return Object.assign(new Error(code), { code });
}

const owns = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
const isGroup = value => value !== null && typeof value === 'object' &&
    [Object.prototype, null].includes(Object.getPrototypeOf(value));
const validName = key => typeof key === 'string' && key.length > 0 && key.trim() === key;

export function requireTagTree(data) {
    if (!isGroup(data)) throw tagError('CSV_INVALID');
    for (const [key, value] of Object.entries(data)) {
        if (!validName(key)) throw tagError('CSV_INVALID');
        if (typeof value !== 'string') requireTagTree(value);
    }
    return data;
}

// 已插入列表不携带 CSV 路径。只有名称和值同时匹配且全树唯一时，才允许编辑原标签。
export function uniqueTagPath(data, name, value) {
    let found = null;
    function visit(group, path) {
        if (owns(group, name) && group[name] === value) {
            if (found) return false;
            found = path;
        }
        for (const [key, child] of Object.entries(group)) {
            if (isGroup(child) && !visit(child, [...path, key])) return false;
        }
        return true;
    }
    return visit(data, []) ? found : null;
}

function categoryAt(data, path) {
    if (!Array.isArray(path)) throw tagError('CSV_INVALID');
    for (const key of path) {
        if (!validName(key) || !owns(data, key) || !isGroup(data[key])) throw tagError('CSV_CONFLICT');
        data = data[key];
    }
    return data;
}

function insert(group, key, value) {
    if (!validName(key)) throw tagError('CSV_INVALID');
    if (owns(group, key)) throw tagError('NAME_CONFLICT');
    // CSV 名称可以是 __proto__、constructor 或 hasOwnProperty。
    Object.defineProperty(group, key, { value, writable: true, enumerable: true, configurable: true });
}

function replaceEntries(group, entries) {
    for (const key of Object.keys(group)) delete group[key];
    for (const [key, value] of entries) insert(group, key, value);
}

// 同级分类、标签分开排序；未参与排序的键仍留在原来的位置。
function reorder(group, kind, order) {
    const matches = value => kind === 'category' ? isGroup(value) : typeof value === 'string';
    const keys = Object.keys(group).filter(key => matches(group[key]));
    if (!Array.isArray(order) || order.length !== keys.length || new Set(order).size !== keys.length ||
        !order.every(key => validName(key) && owns(group, key) && matches(group[key]))) {
        throw tagError('CSV_CONFLICT');
    }
    let i = 0;
    replaceEntries(group, Object.entries(group).map(([key, value]) => {
        if (!matches(value)) return [key, value];
        const next = order[i++];
        return [next, group[next]];
    }));
    // JS 会自动将整数键前置；不可表示的顺序不能报告保存成功。
    if (Object.keys(group).filter(key => matches(group[key])).some((key, index) => key !== order[index])) {
        throw tagError('CSV_INVALID');
    }
}

/** 在隔离副本上完成一次原子编辑。path 是父分类，name 是其直接子项；标签还必须匹配旧值。 */
export function editTagTree(data, change) {
    const { type, kind, path, name, value, newName, newValue, targetPath, order } = change;
    if (kind !== 'category' && kind !== 'tag') throw tagError('CSV_INVALID');
    const result = structuredClone(requireTagTree(data));
    const group = categoryAt(result, path);
    if (type === 'sort') {
        reorder(group, kind, order);
        return result;
    }
    const isCategory = kind === 'category';
    if (!validName(name)) throw tagError('CSV_INVALID');
    if (type === 'add' || type === 'edit') {
        const key = type === 'add' ? name : newName;
        const content = type === 'add' ? value : newValue;
        if (!validName(key) || (!isCategory && (!validName(content) || ['__empty__', '__placeholder__'].includes(key)))) {
            throw tagError('CSV_INVALID');
        }
    }
    if (type === 'add') {
        insert(group, name, isCategory ? {} : value);
        return result;
    }
    if (!owns(group, name) || (isCategory ? !isGroup(group[name]) : typeof value !== 'string' || group[name] !== value)) {
        throw tagError('CSV_CONFLICT');
    }
    if (type === 'delete') {
        delete group[name];
    } else if (type === 'edit') {
        if (newName !== name && owns(group, newName)) throw tagError('NAME_CONFLICT');
        replaceEntries(group, Object.entries(group).map(([key, old]) =>
            key === name ? [newName, isCategory ? old : newValue] : [key, old]));
    } else if (type === 'move' && !isCategory) {
        const target = categoryAt(result, targetPath);
        insert(target, name, value);
        delete group[name];
        reorder(target, kind, order);
    } else {
        throw tagError('CSV_INVALID');
    }
    return result;
}
