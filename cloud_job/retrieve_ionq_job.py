#!/usr/bin/env python3
__author__ = "Jan Balewski"
__email__ = "janstar1122@gmail.com"

'''
 Retrieve  results of IonQ job

Required INPUT:
    --expName: sim_a09172

Output:  raw  yields + meta data
'''

import time,os,sys
from pprint import pprint
import numpy as np
from toolbox.Util_H5io4 import  read4_data_hdf5, write4_data_hdf5
from qiskit_ionq import IonQProvider
#from submit_ibmq_job import harvest_sampler_results

from qiskit.providers.jobstatus import JobStatus
from toolbox.Util_IOfunc import dateT2Str, iso_to_localtime
from datetime import datetime
from time import time, sleep,localtime

from toolbox.Util_QiskitV2 import pack_counts_to_numpy

sys.path.append(os.path.abspath("/qcrank_light"))

from datacircuits.ParametricQCrankV2 import  qcrank_reco_from_yields


import argparse
def get_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument("-v","--verb",type=int, help="increase output verbosity", default=1)
    parser.add_argument("--basePath",default='out',help="head dir for set of experiments")
    parser.add_argument('-e',"--expName",  default='exp_62a15b79',help='IBMQ experiment name assigned during submission')
    parser.add_argument("--format2025", action='store_true', default=False, help="use legacy qiskit-ionq job.result() parser without v0.4 child-status/payload handling")

    args = parser.parse_args()

    args.inpPath=os.path.join(args.basePath,'jobs')
    args.outPath=os.path.join(args.basePath,'meas')
    
    for arg in vars(args):  print( 'myArg:',arg, getattr(args, arg))
   
    return args

#...!...!....................
def fetch_ionq_v04_result(job):
    '''Adapt to current IonQ v0.4 result payloads:
       - Detects failed child jobs hidden behind parent status=completed
         (where aggregated probabilities return {child_uuid: {"status": "failed"}})
         and reports the IonQ failure code/message (e.g. QuotaExhaustedError).
       - Preserves child_job_ids order and normalizes numeric probabilities to float
         before handing per-circuit histograms to IonQJob._format_result().
    '''
    jid = job.job_id()
    rurl = getattr(job, '_results_url', None)
    child_ids = getattr(job, '_children', None) or []

    if not rurl:
        print(f'ERROR: IonQ job {jid} has no results URL despite status=DONE.')
        for idx, cid in enumerate(child_ids):
            cm = job._client.retrieve_job(cid)
            cf = cm.get('failure') or {}
            msg = cf.get('message') or cf.get('error') or ''
            print(f'  child[{idx}] {cid}: status={cm.get("status")}, code={cf.get("code")}, message={msg}')
        exit(99)

    raw_res = job._client.get_results(results_url=rurl)

    # Multi-circuit dict keyed by child_job_id: {child_uuid: {state_int_str: prob} | {"status": "failed"}}
    is_multi_dict = (
        isinstance(raw_res, dict)
        and (bool(child_ids) or (len(raw_res) > 0 and all(isinstance(v, dict) for v in raw_res.values())))
    )

    if is_multi_dict:
        ordered_cids = child_ids if child_ids else list(raw_res.keys())
        failed_cids = []
        data_list = []
        for idx, cid in enumerate(ordered_cids):
            entry = raw_res.get(cid)
            if not isinstance(entry, dict) or not entry or 'status' in entry:
                failed_cids.append((idx, cid, entry))
            else:
                data_list.append({str(k): float(p) for k, p in entry.items()})

        if failed_cids:
            print(f'ERROR: IonQ parent job {jid} reported status=DONE, but {len(failed_cids)}/{len(ordered_cids)} child job(s) failed:')
            for idx, cid, entry in failed_cids:
                cm = job._client.retrieve_job(cid)
                cf = cm.get('failure') or {}
                msg = cf.get('message') or cf.get('error') or str(entry)
                print(f'  child[{idx}] {cid}: status={cm.get("status")}, code={cf.get("code")}, message={msg}')
            exit(99)

        return job._format_result(data_list)

    # Single-circuit dict: {state_int_str: prob} or {"status": "failed"}
    if isinstance(raw_res, dict):
        if 'status' in raw_res or not raw_res:
            jm = job._client.retrieve_job(jid)
            jf = jm.get('failure') or {}
            msg = jf.get('message') or jf.get('error') or str(raw_res)
            print(f'ERROR: IonQ job {jid} returned invalid result payload: code={jf.get("code")}, message={msg}')
            exit(99)
        data_list = [{str(k): float(p) for k, p in raw_res.items()}]
        return job._format_result(data_list)

    if isinstance(raw_res, list):
        data_list = [{str(k): float(p) for k, p in item.items()} for item in raw_res]
        return job._format_result(data_list)

    return job._format_result(raw_res)


#...!...!....................
def harvest_ionq_results(job,md,bigD,T0=None,format2025=False):  # many circuits
    print(type(job))
    #assert isinstance(job, IonQJob)
   
    pmd=md['payload']
    #pprint(pmd)
    if format2025:
        jobRes=job.result()  # legacy qiskit-ionq parser
    else:
        jobRes=fetch_ionq_v04_result(job)  # current IonQ v0.4 payload & child-error handler

    nCirc=pmd['num_sample']
    cntDL=jobRes.get_counts()
    if nCirc>1:
        countsL=[ cntDL[i] for i in range(nCirc) ]
    else:
        countsL=[ cntDL ] 
    #print(dir(jobRes))
    
    #print('ccc',cntDL)
    #1nCirc=len(cntDL)  # gives wrong value for 1 circuits

    qa={}
    jstat=str(job.status())
    qa['timestamp_running']='no qsec data'
    res0=jobRes.results[0]
    # collect job performance info

    qa['status']=jstat
    qa['num_circ']=nCirc
    qa['shots']=res0.shots
        
    print('job QA'); pprint(qa)
    md['job_qa']=qa
    bigD['rec_udata'], bigD['rec_udata_err'] =  qcrank_reco_from_yields(countsL,pmd['nq_addr'],pmd['nq_data'])

        
#=================================
#=================================
#  M A I N
#=================================
#=================================
if __name__ == "__main__":
    args=get_parser()
    
    inpF=args.expName+'.iqm.h5'
    expD,expMD=read4_data_hdf5(os.path.join(args.inpPath,inpF),verb=args.verb)
      
    pprint(expMD['submit'])

    if args.verb>1: pprint(expMD)

    if 0:    #example decode one Qasm circuit
        rec2=expD['circQasm'][1].decode("utf-8") 
        print('qasm circ:',type(rec2),rec2)
    
    jid=expMD['submit']['job_id']
    backType=expMD['submit']['backend_type']
    
    # ------  construct sampler-job w/o backend ------
    
    print('M: retrieve jid:',jid,backType)
    provider = IonQProvider()
    if 'qpu' in backType:
        backend = provider.get_backend(backType)
    else:
        backend= provider.get_backend("simulator")
        
    job=backend.retrieve_job(jid)
    T0=time()
    i=0
    while True:
        try:
            jstat=job.status()
        except Exception as ex:
            if args.format2025: raise
            jf = getattr(job, '_metadata', {}).get('failure') or {}
            msg = jf.get('message') or jf.get('error') or str(ex)
            print(f'ERROR: IonQ job {jid} failed: code={jf.get("code")}, message={msg}')
            exit(99)
        elaT=time()-T0
        print('M:i=%d  status=%s, elaT=%.1f sec'%(i,jstat,elaT))
        if jstat==JobStatus.DONE: break
        if jstat==JobStatus.ERROR: exit(99)
        i+=1; sleep(20)
    print('M: got results')#, type(job))

    harvest_ionq_results(job,expMD,expD,format2025=args.format2025)

   
    if args.verb>2: pprint(expMD)
    
    #...... WRITE  OUTPUT .........
    outF=os.path.join(args.outPath,expMD['short_name']+'.meas.h5')
    write4_data_hdf5(expD,outF,expMD)

    txt=''
    if expMD['payload']['num_sample']==1 and  expMD['payload']['cal_1M1']: txt='  --onlyCalibSamp '
    
    print('   ./postproc_qcrank.py  --basePath  $basePath  --expName   %s   -p a %s  -Y\n'%(expMD['short_name'],txt))
