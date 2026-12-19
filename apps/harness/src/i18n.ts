import {createContext,useContext} from 'react';
export type Lang='zh'|'en';
export const Language=createContext<Lang>('zh');
export function useText(){const lang=useContext(Language);return (zh:string,en:string)=>lang==='zh'?zh:en;}
export const statusText:Record<string,[string,string]>={
 draft:['研究草稿','Research draft'],awaiting_input:['等待输入','Awaiting input'],queued:['排队中','Queued'],preparing:['准备结构','Preparing structures'],submitted:['已提交','Submitted'],running:['计算中','Running'],collecting:['保存结果','Collecting results'],reconciling:['核对云端状态','Reconciling task'],cancel_requested:['正在取消','Cancelling'],succeeded:['已完成','Completed'],failed:['运行失败','Failed'],cancelled:['已取消','Cancelled'],awaiting_preparation:['等待准备方案','Preparation required'],structural_view:['结构查看','Structure view'],docking_eligible:['对接结构就绪','Docking structure ready'],pending_review:['需结构复核','Structure review required'],sequence_ready:['序列已生成','Sequence ready'],awaiting_structure:['等待对接结构','Awaiting docking structure']
};
