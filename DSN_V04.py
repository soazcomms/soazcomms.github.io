#----
version="DSN_python V04.3"
version_date="12/27/2026"
print("DSN_V04.py version ",version_date)
#----
#     Original FORTRAN written by A.D. Grauer
#     Converted to python and expanded by E.E. Falco
#     This program reads from an SQM or TESS output file
# Modus operandi:
#     python DSN_V04.py DataFile
#----
# IMPORTS
import warnings
warnings.filterwarnings('ignore')
#
import datetime
from datetime import date, time,  timedelta
from datetime import datetime as dt
import juliandate as jd
import pytz  # for time zones
import numpy as np
from numpy import arange
from numpy.polynomial import Polynomial as P
import pandas as pd
import os
import csv
import time
import sys
import re
import astropy.units as u
import astropy.coordinates as coord
from astropy.time import Time
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, Galactic
from astropy.coordinates import get_sun, get_body
def get_moon(t, location=None):  # get_moon was removed in astropy 7; works on old and new
    return get_body("moon", t, location)
from astropy.io import fits
from scipy.optimize import curve_fit
import ephem
from fuzzywuzzy import fuzz, process
from github import Github
from pathlib import Path
#
# INITIALIZATIONS
#
ihead=0
mag_zero=21.15 # Bará et al. 2019 zeropoint
JD_midnight = 0.7916667 # local midnight for each night in UTC, hours
JD_2AM = 0.875 # hours for 2AM in UTC
JD_4AM = 0.958333 # hours for 4AM in UTC
JD_3sep2017 = 2458000 # 3 sep 2017 JD
nentries=150000
nxy=5000
sepcol=";"
# factor to convert to nW/cm^2/sr from 21 msas
fnwcm2sr = 0.05746 # 0.063*10**((21-21.15)/2.5) to adjust to Bará scale
#
imoon=np.full(nentries,10)
isun=np.full(nentries,1)
ts=np.zeros(nentries)
sunalt=np.zeros(nentries)
#
x=np.zeros(nxy)
y=np.zeros(nxy)
nstart=np.full(nxy,0)
nend=np.full(nxy,0)
night_count=np.full(nentries,0)
SQM=np.zeros(nentries)
chisquared=np.zeros(nentries)
Etempc=np.zeros(nentries)
Stempc=np.zeros(nentries)
volt=np.zeros(nentries)
freq=np.zeros(nentries)
moonalt=np.zeros(nentries)
# want the following set to True for pd columns w/o whines
pd.options.mode.copy_on_write = True
#     DSN SQM or TESS site Information
cols_sites = ['long','lat','el','sensor','ihead','dark',
              'bright','Site']

DSNsites_path = "./"

import os

DSNsites_path = "./"

if "TESTING" in os.environ and os.environ["TESTING"]:
    DSNsites_path = os.getenv("DSNdata")   # your old working test behavior
    print("+++++++++++++++TESTING:", DSNsites_path)

infile_sites = DSNsites_path + "DSNsites.csv"

frame_sites=pd.read_csv(infile_sites,header=None,skiprows=1,sep=',')
frame_sites.columns=cols_sites
#print(frame_sites)
frame_sites.index = np.arange(1, len(frame_sites) + 1)
# site data from DSNsites.csv
site_names=frame_sites.Site
#print("\t\tKnown sites\n","Site No.\t\t Name")
#print(site_names)
# Define functions, using astropy functions
#**************
#      Compute rise/set times and altitude above horizon
#**************new altsun
def altsun1(tlat,tlong,tele,utc):
    sun_time = Time(utc) #UTC time
    loc = EarthLocation.from_geodetic(tlong,tlat,tele)
    altaz = AltAz(obstime=sun_time, location=loc)
    alt_ang = get_sun(sun_time).transform_to(altaz).alt.degree
    return alt_ang
#**************new altmoon
def altmoon1(tlat,tlong,tele,utc):
    moon_time = Time(utc) #UTC time
    loc = EarthLocation.from_geodetic(tlong,tlat,tele)
    altaz = AltAz(obstime=moon_time, location=loc)
    alt_ang = get_moon(moon_time).transform_to(altaz).alt.degree
    return alt_ang
#**************moon phase with ephem
def moon_phase1(tlat,tlong,utc):
    moon=ephem.Moon()
    observer = ephem.Observer()
    observer.lat = tlat
    observer.long = tlong
    observer.date = utc
    moon.compute(observer)
    return moon.moon_phase
#***************new MW calc
#***************** second version of altMW, 
#******************
#********************polynomial fitting function for cloud detection
def mycurve_fit(x, y, ndata, degree):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)

    # remove NaN / Inf
    good = np.isfinite(x) & np.isfinite(y)
    x = x[good]
    y = y[good]

    # cannot fit polynomial
    if len(x) < degree + 1:
        return 1.E-5

    # all x values identical
    if np.ptp(x) == 0:
        return 1.E-5

    xxx = x - np.mean(x)

    try:
        y_poly = np.polyfit(xxx, y, degree)
    except (np.linalg.LinAlgError, ValueError):
        return 1.E-5

    y_fit = np.poly1d(y_poly)
    y_dif = y_fit(xxx) - y

    chi2 = np.max([np.sum(y_dif*y_dif), 1.E-5])
    return chi2
#def mycurve_fit(x, y, ndata,degree):
#    xxx=x-np.mean(x)
#    y_poly=np.polyfit(xxx,y,degree)
#    y_fit=np.poly1d(y_poly)
#    y_dif=y_fit(xxx)-y
#    chi2 = np.max([np.sum((y_dif)*(y_dif)),1.E-5])
#    return chi2 
#***********************
def tloc_ut(frame_sensor, excel_header_rows=0):
    df=frame_sensor.copy()
# Arizona Timezone
    arizona_tz = pytz.timezone("America/Phoenix")
    # Excel stores compact YYMMDDHHMM values as numbers, often with .0.
    # Restore leading zeros and reject malformed or impossible calendar dates
    # before timezone conversion. Keep the original values for diagnostics.
    raw_dates = df["Tloc"].copy()
    date_text = (raw_dates.astype("string").str.strip()
                 .str.replace(r"\.0+$", "", regex=True).str.zfill(10))
    date_text = date_text.where(date_text.str.fullmatch(r"[0-9]{10}", na=False))
    parsed_dates = pd.to_datetime(
        date_text, format="%y%m%d%H%M", exact=True, errors="coerce"
    )
    bad_dates = parsed_dates.isna()
    if bad_dates.any():
        print(f"[XLSX dates] Dropping {int(bad_dates.sum())} of {len(df)} "
              "rows with invalid timestamps (expected YYMMDDHHMM).")
        for row_index, value in raw_dates.loc[bad_dates].iloc[:10].items():
            excel_row = row_index + excel_header_rows + 1
            print(f"  Excel row {excel_row}: Tloc={value!r}")
        if bad_dates.sum() > 10:
            print(f"  ... {int(bad_dates.sum()) - 10} more invalid-date rows dropped.")
    df = df.loc[~bad_dates].copy()
    if df.empty:
        raise ValueError("No valid XLSX timestamps remain after date validation.")
    df["Tloc"] = parsed_dates.loc[~bad_dates]
    df["Tloc"] = df["Tloc"].dt.tz_localize(arizona_tz)
    df["UT"] = df["Tloc"].dt.tz_convert("UTC")
    ut = df["UT"].dt.strftime('%Y-%m-%dT%H:%M:%S Z')
    df["Tloc"]=df["Tloc"].dt.tz_localize(None)
    df["UT"]=df["UT"].dt.tz_localize(None)
    return ut,df
#***************one-point outlier (spike) filter
# A reading is a spike when it stands out from its four neighbours (two on each
# side): its offset from their median must exceed SPIKE_DMAG AND exceed
# SPIKE_K times the neighbours' own range. Quiet neighbours (clear sky, steady
# cloud) let a 1-mag spike through the test; jumpy neighbours (moonlit broken
# cloud, twilight slopes) raise the bar, so real sky variations are kept.
# All five readings must lie in the same night with no gap longer than
# SPIKE_MAXGAP read intervals.
SPIKE_DMAG = 1.0    # mag, minimum offset from the neighbours' median
SPIKE_K = 2.0       # offset must also exceed SPIKE_K x range of the 4 neighbours
SPIKE_MAXGAP = 2.5  # in units of the read interval
def find_spikes(jdv, mag, read_delta_min):
    jdv = np.asarray(jdv, dtype=float)
    mag = np.asarray(mag, dtype=float)
    n = len(mag)
    spike = np.zeros(n, bool)
    maxgap = SPIKE_MAXGAP * read_delta_min / 1440.
    for i in range(2, n - 2):
        if np.any(np.diff(jdv[i - 2:i + 3]) > maxgap):
            continue
        nb = mag[[i - 2, i - 1, i + 1, i + 2]]
        dev = abs(mag[i] - np.median(nb))
        if dev > SPIKE_DMAG and dev > SPIKE_K * np.ptp(nb):
            spike[i] = True
    # never drop two adjacent readings: that is a real feature, not a spike
    both = spike[:-1] & spike[1:]
    spike[:-1][both] = False
    spike[1:][both] = False
    return spike
#***************
# lambda function center time on local midnight
jdlam=(lambda jd : jd if jd<12 else jd-24)
#**********************
#***************calculate cloud chisquared
def chicalc(JD,SQM,ndata):
# definitions
    icount=len(JD)
    hndata = int((ndata-1)/2)
    nstart1=np.full(icount,0)
    nend1=np.full(icount,0)
# find where local day changes
    jd_thr=6/24
    nstart1=[i+1 for i in range(1,icount-1) if (JD[i+1]-JD[i])>jd_thr]
    nstart1=np.insert(nstart1,0,0)
# set inight
    inight=len(nstart1)
    nend1=[nstart1[i]-1 for i in range(1,len(nstart1))]
    nend1=np.append(nend1,icount-1)
#
    endstart=np.sum(nend1+1-nstart1)-icount
    if endstart != 0:
        print("Night mismatch: ",endstart)
    print("Chicalc: No. of nights ",inight," endstart test ",endstart)
    chisquared = np.zeros(icount)
#
    for ii in range(inight):
        ns=nstart1[ii]
        ne=nend1[ii]
        n1=ns
        n2=n1+ndata+ndata
        n3=ne-ndata-ndata
# low end, fit hndata points instead of full ndata
        chisquared[n1:n2+1]= \
            [mycurve_fit(JD[nn:nn+hndata],SQM[nn:nn+hndata],hndata,2)#dark[nn]) 
                for nn in range(int(n1),int(n2)+1)]
# main, fit ndata points
        chisquared[n2+1:n3] = [mycurve_fit(JD[nn-hndata:nn+hndata],
            SQM[nn-hndata:nn+hndata],ndata,1)#dark[nn]) 
                for nn in range(int(n2)+1,int(n3))]
# high end, fit hndata points instead of full ndata
        chisquared[n3:ne+1]=[mycurve_fit(JD[nn-hndata:nn],
            SQM[nn-hndata:nn],hndata,2)#dark[nn]) 
                for nn in range(int(n3),int(ne)+1)]
    return np.around(chisquared,5)
##################################################################
#MAIN: 
#Ingest raw SQM or TESS files, generate standardized csv tables for
#analysis and visualization
##################################################################
if len(sys.argv) > 1:
    in_file= sys.argv[1]
else:
    print('Argument missing: SQM/TESS input file, try again.')
    quit()
print('Input file :',in_file)
# find the site number
site_dict = {idx: el for idx, el in enumerate(site_names.values)}

#remove the path
site_file = os.path.basename(in_file)
# find the first underscore, last "." and "DSN" in DSNnnn-X_SiteName
iunder=site_file.find('_')
idot=site_file.rfind('.')
idsn=site_file.find('DSN')

# Prefer an exact DSNnnn-X identifier from the parent directory when the
# input basename itself does not contain a DSN identifier.  Files such as
# SQM-V00_all.csv are not site-specific enough for fuzzy matching.
parent_dir = os.path.basename(os.path.dirname(os.path.abspath(in_file)))
parent_match = re.match(r'^(DSN\d{3}-[ST])(?:_|$)', parent_dir)
site_number = None

if idsn < 0 and parent_match:
    parent_dsn = parent_match.group(1)
    parent_rows = frame_sites[
        frame_sites['Site'].astype(str).str.strip().str.startswith(parent_dsn + '_')
    ]
    if len(parent_rows) == 1:
        site_number = int(parent_rows.index[0])
        print("DEBUG site lookup: parent directory", parent_dir,
              "->", frame_sites.loc[site_number, 'Site'].strip())
    elif len(parent_rows) > 1:
        print("WARNING: multiple DSNsites matches for parent", parent_dsn,
              "; falling back to filename fuzzy match")

# Existing fuzzy lookup remains as the fallback for legacy/special filenames.
if site_number is None:
    matches = process.extract(site_file[:iunder], site_dict, limit=1)
    site_number=matches[0][2]+1

if (idsn>0):   
    DSN_name=site_file[idsn:idsn+8]
    site_name=site_names[site_number][iunder:]
    SorT=DSN_name[-1] # S or T
   # for influx formatting
    inf_measurement=site_name
    inf_file=site_name
    iunder=site_names[site_number].rfind('_')+1
    # for influx formatting
    inf_measurement=DSN_name[:6]+SorT+"_"+site_name
    inf_file=inf_measurement+"_"+site_file[idsn+7:idot]
else:      # special cases are idsn<0, e.g. Bonita
    if "DSN" in site_names[site_number]:
        iunder=site_names[site_number].find('_')
        site_name=site_names[site_number][iunder+1:].strip()
        DSN_name=site_names[site_number][:iunder].strip()
        SorT=DSN_name[-1] # S or T
        # for influx formatting
        inf_measurement=DSN_name[:6]+SorT+"_"+site_name
        inf_file=inf_measurement
        print("DEBUG inf_file: ",inf_file)
    else:
        site_name=site_names[site_number].strip()
        DSN_name=site_name
        # for influx formatting
        inf_measurement=site_name
        inf_file=site_name

print("DSN name: ",DSN_name,"Site name: ",site_name," Number: ",site_number)
#
sensor_name = frame_sites.sensor.iloc[site_number-1].strip()
print("Sensor name ",sensor_name)
#
start_time=time.time()
tlong = frame_sites.long.iloc[site_number-1]
tlat = frame_sites.lat.iloc[site_number-1]
#  elevation in meters above sea level
tele = frame_sites.el.iloc[site_number-1]
# Check input file for comment lines, determine separator,
# and determine read interval
n_comments = 0
FMT = ""

if not in_file.endswith('.xlsx'):

    # ------------------------------------------------------------
    # Determine separator ONCE from first non-blank, non-comment line
    # ------------------------------------------------------------
    with open(in_file, 'r') as f:
        for line in f:
            line = line.strip()

            if not line or line.startswith('#'):
                continue

            if ',' in line:
                sepcol = ','
            elif ';' in line:
                sepcol = ';'
            else:
                # whitespace-delimited file (.table, etc.)
                sepcol = None

            break

    if sepcol is None:
        print("Separator: whitespace")
    else:
        print("Separator:", repr(sepcol))

    # ------------------------------------------------------------
    # Now scan timestamps
    # ------------------------------------------------------------
    times = []
    ndata_read = 0

    with open(in_file, 'r') as f:
        for line in f:

            if line.startswith('#'):
                n_comments += 1
                continue

            line = line.strip()

            if not line:
                continue

            if sepcol is None:
                first = line.split(None, 1)[0].strip().strip('"')
            else:
                first = line.split(sepcol, 1)[0].strip().strip('"')
            # Skip header/non-data lines
            if not first[:4].isdigit():
                n_comments += 1
                continue

            # We now have a real data record
            ndata_read += 1

            # Ignore first 10 valid data records
            if ndata_read <= 10:
                continue

            # Determine timestamp format from first usable record
            if FMT == "":
                if "T" in first:
                    FMT = "%Y-%m-%dT%H:%M:%S.%f"
                else:
                    FMT = "%Y-%m-%d %H:%M:%S"
            try:
                times.append(dt.strptime(first, FMT))
            except ValueError:
                print("Bad timestamp:", repr(first))
                continue

            # Need 51 timestamps to calculate 50 intervals
            if len(times) == 51:
                break

    if len(times) < 51:
        print("Only found", len(times),
              "usable timestamps after first 10 entries; need 51, QUIT.")
        sys.exit(0)

    # ------------------------------------------------------------
    # Calculate mode of first 50 consecutive time intervals
    # ------------------------------------------------------------
    deltas = np.array([
        (times[i + 1] - times[i]).total_seconds()
        for i in range(50)
    ])

    values, counts = np.unique(deltas, return_counts=True)
    
    mode_delta = values[np.argmax(counts)]

    read_delta = mode_delta / 60.

    print("Found ", n_comments, " comment/header lines")
    print("Read delta mode:", mode_delta, "sec =", read_delta, "min")

else:

    read_delta = 10.
    year_xlsx = 2000 + int(Path(in_file).stem.split("_")[-1])
#
if n_comments == 0:
    ihead = 1
else:
    ihead = n_comments

# ndata is number of points used in cloud detection.
# Only two samplings are used:
#   5-min cadence  -> ndata = 19 (interior window 18 readings = 90 min)
#   10-min cadence -> ndata = 9  (interior window 8 readings = 80 min)
# Faster cadences (1-min etc.) are resampled to 5 min below and use ndata = 19.

if read_delta < 4.:
    resample_5min = True
    ndata = 19
elif read_delta < 7.5:
    resample_5min = False
    ndata = 19
else:
    resample_5min = False
    ndata = 9
# open the file to open with pandas
i_file=open(in_file,'r')
# 2 sensor types
# for chisquared measurement
if sensor_name == 'SQM':
    frame_cols=['UT','Tloc','Etempc','volt','SQM','irec']
if sensor_name == 'SQM3': # HG format in Box
    frame_cols=['UT','Tloc','SQM','Etempc']
#        'Precip','SQM','Stempc','Battery','Dtempc']
#if site_number == 12: # Bonita unassigned
#        'Precip','SQM','Stempc','Battery','Dtempc']
if sensor_name == 'SQM2': # NOIRLab, Gilinsky
    frame_cols=['UT','Tloc','Etempc','counts','freq','SQM']
# UTC Date & Time, Local Date & Time, Temperature, Counts, Frequency, MSAS
# YYYY-MM-DDTHH:mm:ss.fff;YYYY-MM-DDTHH:mm:ss.fff;Celsius;number;Hz;mag/arcsec^2
if sensor_name == 'TESS':
    frame_cols=['UT','Tloc','tamb','tsky','SQM']
    use_cols=[0,1,2,3,5]

if 'JB' in site_name:
    head_skip=0 # special case of TESS data from John B
else:
    head_skip=4
#
# frame_sensor is a dataframe with the data from input file(s)
if sensor_name == 'SQM1': # .xlsx data
    if site_name == 'Sugarloaf':
        RHmax=50.
        Etempcmax=10.
#        SQMmax=22.4
        orig_cols = ['Tloc', 'Solar', 'Winds', 'Windd', 'Etempc', 'RH',
                 'Barom', 'Precip','SQM', 'Stempc', 'Battery', 'Dtempc']
    else:
        RHmax=50.  # just in case we want other values for Bonita
        Etempcmax=10.
#        SQMmax=22.4
        orig_cols = ['Tloc', 'Precip', 'SQM', 'Stempc', 'Solar','Winds',
                     'Windd','Etempc','RH','Barom', 'Battery', 'Dtempc']
    frame_sensor=pd.read_excel(in_file,header=None, skiprows=head_skip)
    frame_sensor.columns=orig_cols
    frame_sensor.drop(['Solar','Windd','Barom','Precip','Stempc','Dtempc'],
                      axis=1, inplace=True)
    try:
        UT,frame_sensor = tloc_ut(frame_sensor, excel_header_rows=head_skip)
    except ValueError as exc:
        print(f"ERROR: {exc} Input file: {in_file}")
        sys.exit(1)
    # XLSX-only sanity filters (meteo)
    # Drop non-physical values: Etempc < -10 C, RH < 0
    # Log counts before/after with print()
    _n_before = len(frame_sensor)
    if 'Etempc' in frame_sensor.columns:
#        print('Etempc min max: ',frame_sensor['Etempc'].min(),frame_sensor['Etempc'].max())
        frame_sensor['Etempc'] = pd.to_numeric(frame_sensor['Etempc'], errors='coerce')
        frame_sensor = frame_sensor[frame_sensor['Etempc'] >= -10]
    if 'RH' in frame_sensor.columns:
#        print('RH min max: ',frame_sensor['RH'].min(),frame_sensor['RH'].max())
        frame_sensor['RH'] = pd.to_numeric(frame_sensor['RH'], errors='coerce')
        frame_sensor = frame_sensor[frame_sensor['RH'] >= 0]
    _n_after = len(frame_sensor)
    print(f"[XLSX filter] rows before={_n_before}, after={_n_after}, dropped={_n_before-_n_after}")
#
elif sensor_name == 'TESS':
    frame_sensor=pd.read_csv(in_file,header=None,skiprows=ihead,sep=sepcol,usecols=use_cols)
    frame_sensor.columns=frame_cols
#    print(frame_sensor.head(50))
    frame_sensor.rename(
        columns={"mag":"SQM","Time":"Tloc","tsky":"Stempc",
                 "tamb":"Etempc"},inplace=True)
else:
    if sepcol is None:
        frame_sensor = pd.read_csv(in_file,header=None,skiprows=ihead,
            sep=r'\s+'
        )
    else:
        frame_sensor = pd.read_csv(in_file,header=None,skiprows=ihead,
            sep=sepcol
        )
    len_cols=len(frame_sensor.columns)
    if sensor_name == 'SQM3': # HG Box data, full or reduced column layout
        # DSN_box_to_dat.py removes JD/LST and other columns. Read names,
        # not fixed positions, so both original and reduced exports work.
        required = ['utc time', 'local time', 'sb', 't']
        header_cols = None
        with open(in_file, newline='') as header_file:
            for _ in range(ihead):
                line = header_file.readline()
                if not line:
                    break
                candidate = [name.strip().lower() for name in
                             next(csv.reader([line.lstrip('#').strip()]))]
                if all(name in candidate for name in required):
                    header_cols = candidate
                    break
        if header_cols is None or len(header_cols) != len(frame_sensor.columns):
            raise ValueError(
                "SQM3 header does not match the data columns; expected "
                "UTC time, local time, SB and T. Check the input header."
            )
        use_cols = [header_cols.index(name) for name in required]
        print("SQM3 columns (1-based):", dict(zip(required,
                                                  [i + 1 for i in use_cols])))
        frame_sensor = frame_sensor.iloc[:, use_cols].copy()
        frame_cols = ['UT', 'Tloc', 'SQM', 'Etempc']
    elif sensor_name == 'SQM4':
        frame_cols=['UT','Tloc','Etempc','number','freq','SQM'] # Winer
    # relabel columns
    frame_sensor.columns=frame_cols

# Decide the sampling from the WHOLE file, not just its first readings:
# median interval < 4 min -> thin to one reading per 5-min UTC bin, ndata = 19
# 4-7.5 min -> ndata = 19; >= 7.5 min -> ndata = 9
if "UT" in frame_sensor.columns:
    _utc_all = pd.to_datetime(frame_sensor["UT"], utc=True, errors="coerce")
    _dt = _utc_all.sort_values().diff().dt.total_seconds().div(60.)
    _dt = _dt[(_dt > 0) & (_dt < 60.)]
else:
    _utc_all = None
    _dt = pd.Series(dtype=float)
if len(_dt) > 0:
    read_delta = float(_dt.median())
    frac_short = float((_dt < 4.).mean())
else:
    frac_short = 0.
resample_5min = (read_delta < 4. or frac_short > 0.2) and _utc_all is not None
ndata = 19 if (resample_5min or read_delta < 7.5) else 9
# Enforce a minimum spacing between kept readings on EVERY file, not only fast ones:
#  - fast (1-min) or mixed files: keep a reading only if >= 270 s after the last kept one -> 5-min sampling
#  - regular 5-min files: drop readings < 180 s after the last kept one (duplicate / doubled-logger readings)
#  - regular 10-min files: same, with 360 s
# For a clean file at its nominal cadence nothing is dropped.
if _utc_all is not None:
    min_sep = 270 if resample_5min else (180 if read_delta < 7.5 else 360)
    valid = _utc_all.notna()
    frame_sensor = frame_sensor.loc[valid].copy()
    utc = _utc_all.loc[valid]
    order = np.argsort(utc.values, kind="stable")
    tsec = utc.values[order].astype("datetime64[s]").astype(np.int64)
    keep = np.zeros(len(tsec), bool)
    last = None
    for i, ti in enumerate(tsec):
        if last is None or ti - last >= min_sep:
            keep[i] = True
            last = ti
    n_before = len(frame_sensor)
    frame_sensor = frame_sensor.iloc[order[keep]].copy()
    frame_sensor.reset_index(drop=True, inplace=True)
    n_drop = n_before - len(frame_sensor)
    if n_drop:
        kept_t = utc.values[order][keep]
        drop_t = pd.to_datetime(utc.values[order][~keep], utc=True)
        days = pd.Series(drop_t.strftime("%Y-%m-%d")).value_counts().sort_index()
        print(f"Minimum spacing {min_sep} s: dropped {n_drop} of {n_before} readings "
              f"(UTC dates: {', '.join(f'{d} {n}' for d, n in days.items())})")
print(f"Read interval (whole-file median): {read_delta:.2f} min; {frac_short:.0%} of intervals < 4 min; "
      f"thinned to 5 min: {'yes' if resample_5min else 'no'}; points for chisquared: {ndata}")
#
# for TESS1, period is 1 min, bring it down to 5 min
if sensor_name == 'TESS1':
    frame_sensor.rename(
        columns={"mag":"SQM","Time":"Tloc","tsky":"Stempc",
                "tamb":"Etempc"},inplace=True)
    lenJ = len(frame_sensor)
    local_time = [frame_sensor.Tloc.iloc[i] for i in range(lenJ)]
# Localize the datetime object to your local timezone
    local_time_aware = [local_time[i].tz_localize("America/Phoenix") for i in range(lenJ)]
# Convert the localized datetime object to UTC
    utc_time_John = [local_time_aware[i].tz_convert(None) for i in range(lenJ)]
    frame_sensor.insert(0, "UT", utc_time_John)
icount0=len(frame_sensor)
# drop duplicates, as in OR data
frame_sensor.drop_duplicates(inplace=True)
icount=len(frame_sensor)
print('Total number of data: ',icount,'dups dropped ',
      icount0-icount,' from ',in_file)
#
# correct UT for bad time shift
UTC=frame_sensor.UT
#
icount=len(frame_sensor)
nsite=np.full((icount),site_number)
#
JD_midnight_2=np.full(icount,JD_midnight) # default is offset 7h to UT
#
if (site_number>1): # for AZ
    df=frame_sensor[['UT','Tloc']]
#    df["UT"] = pd.to_datetime(df["UT"], format="%Y-%m-%d %H:%M:%S")
    df['UT'] = pd.to_datetime(df['UT'], utc=True)
    df['Tloc'] = pd.to_datetime(df['Tloc']).dt.tz_localize('America/Phoenix')
    df['Tloc_utc'] = df['Tloc'].dt.tz_convert('UTC')
    # Now subtraction is valid
    ut_tloc = (df['UT'] - df['Tloc_utc']) / pd.Timedelta(hours=1)
#    ut_tloc=(pd.to_datetime(df.UT)-pd.to_datetime(df.Tloc))/\
#            pd.Timedelta(hours=1)
    ut_tloc_bad=np.where(ut_tloc!=0)[0]

    if (len(ut_tloc_bad)>0):
#        df.Tloc=pd.to_datetime(df.UT).dt.tz_localize('America/Phoenix')
#        df.Tloc=df.Tloc.dt.tz_convert(None)        
        frame_sensor.Tloc=df.Tloc
    print("Adjusted ",len(ut_tloc_bad)," UT values for AZ")
if (site_number==1): # for New Mexico
    df=frame_sensor[['UT','Tloc']]
    ut_tloc=(pd.to_datetime(df.UT)-pd.to_datetime(df.Tloc))/\
            pd.Timedelta(hours=1)
    ut_tloc_reg=np.where(ut_tloc==6)[0]
    JD_midnight_reg=np.around(JD_midnight-1./24.,6) # NM UT midnight for DST
    JD_midnight_2[ut_tloc_reg]=JD_midnight_reg
#    ut_tloc_bad=np.where(ut_tloc!=6)[0]
#    if (len(ut_tloc_bad)>0):
#        df.Tloc=pd.to_datetime(df.UT).dt.tz_localize('Etc/GMT-6')
#        df.Tloc=df.Tloc.dt.tz_convert(None)        
    frame_sensor.Tloc=df.Tloc
    print("Adjusted ",len(ut_tloc_reg)," UT values for NM")
#
frame_sensor['JD_mid']=JD_midnight_2 # add JD_midnight value as new column
UTC=frame_sensor.UT
Tloc=frame_sensor.Tloc
JD =pd.DatetimeIndex(frame_sensor['UT']).to_julian_date()
if not JD.is_monotonic_increasing:
    for i in range(len(JD)-1):
        i1=i+1
        if JD[i1]<JD[i]:
            print(i,JD[i],JD[i1],Tloc[i],Tloc[i1],frame_sensor.iloc[i-5:i+5])
    print('JD not monotonic, QUIT')
    quit()

# new altsun uses astropy sun routines
sunalt = altsun1(tlat,tlong,tele,list(UTC)) # calculates the whole vector of values
# Set the Sun flag to 0 when Sun below one of the angles below...
sun_dark = -18.
sun_8 = -8.0 # allow brighter sun (mainly SQM1)
sun_6 = -6.0 # "
sun_5 = -5.0 # "
sun_4 = -4.0 # "
sun_3 = -3.0 # "
isun = [0 if sunalt[i]<=sun_3 else 10 for i in range(icount)] # all data
dark = [1 if sunalt[i]<=sun_dark else 2 for i in range(icount)] # night
# sun_index contains all indices with sun below criterion above
#
sun_index=[i for i in range(icount) if isun[i]==0]
len_sun = len(sun_index)
df=frame_sensor.iloc[sun_index]
############################################
# DROP entries outside sun limit above
############################################
frame_sensor=df.reset_index(drop=True)
# icount: number of SQM data points filtered by sun limit above
icount=len(frame_sensor)
#
print('Number of entries after sun filter: ',icount)
if (icount == 0):
    print(f"No useful data in {in_file}, QUIT.")
    sys.exit(0)
#
#  Calculate JD and JDM
JD =pd.DatetimeIndex(frame_sensor['UT']).to_julian_date()
JD_mid=frame_sensor.JD_mid.values
JDM = [jdlam(np.around(np.modf(JD[i]-JD_mid[i])[0]*24,5)) 
       for i in range(icount)]
print('First and Last JD :',np.around(JD[0],5),np.around(JD[-1],5))
# reorder sunalt, dark for data filtered by sun limit
sunalt=[sunalt[ii] for ii in sun_index]
dark=[dark[ii] for ii in sun_index]
#
# Determine the number of nights = inight
# Determine the start and end points of each night for all Sun elevations
jd_thr=6/24.# threshold JD in day units
nst_thr=3*ndata # smallest allowed number of data in a night
nstart1=np.full(icount,0)
nend1=np.full(icount,0)
# JD jumps by >jd_thr from night to night
nstart1=[i+1 for i in range(1,icount-1) if (JD[i+1]-JD[i])>jd_thr]
nstart1=np.insert(nstart1,0,0) # always start at 0
nend1=[nstart1[i]-1 for i in range(1,len(nstart1))]
nend1=np.append(nend1,icount-1) # add the very last index
#
endstart=np.sum(nend1+1-nstart1)-icount
if endstart != 0:
    print("Night mismatch: ",endstart)
#
inight=len(nstart1) # number of nights to process
#####################################
# DROP nights with no. entries < nst_thr
#####################################
nsun=np.full(icount,0)
for i in range(inight):
    ijump=0
    if (nend1[i]-nstart1[i]<nst_thr):
#        print(i,nend1[i]-nstart1[i],nst_thr)
        ijump=10
    nsun[int(nstart1[i]):int(nend1[i]) + 1] = ijump
nst_index=[i for i in range(icount) if nsun[i]==0]
#####################################
# FILTERED nights
#####################################
print('Number of entries ',icount,' after filtering: ',len(nst_index))
if len(nst_index)==0:
    print("INSUFFICIENT No. of readings:")
    print(frame_sensor.head())
    quit()
icount=len(frame_sensor)
# cleanup sunalt, FINAL VERSION
SQM=np.array(frame_sensor.SQM.values)
nst_index=[i for i in range(icount) if nsun[i]==0 and SQM[i]>1.] # reset it
# drop one-point outliers (spikes) before the chisquared fit
_spk = find_spikes(JD[nst_index], SQM[nst_index], read_delta)
if _spk.any():
    _spk_idx = [nst_index[k] for k in np.where(_spk)[0]]
    for k in _spk_idx:
        print(f"Spike dropped: {frame_sensor.UT.iloc[k]} SQM {SQM[k]:.2f} "
              f"(neighbours {SQM[nst_index[nst_index.index(k)-1]]:.2f}, "
              f"{SQM[nst_index[nst_index.index(k)+1]]:.2f})")
    nst_index = [nst_index[k] for k in range(len(nst_index)) if not _spk[k]]
print(f"One-point outlier filter: dropped {int(_spk.sum())} readings")
df=frame_sensor.iloc[nst_index]
frame_sensor=df.reset_index(drop=True)
if frame_sensor.empty:
    sys.exit("No valid SQM readings remain after the night-length and SQM > 1 "
             "filters. Check the input magnitude column and missing values.")
# REALIGN sunalt,dark,JD
sunalt=[sunalt[ii] for ii in nst_index]
dark=[dark[ii] for ii in nst_index]
JD=np.array([JD[ii] for ii in nst_index])
icount=len(sunalt)
# frame_sensor is now CLEAN
SQM=np.array(frame_sensor.SQM.values)
tloc=pd.DatetimeIndex(frame_sensor.Tloc)
locyr=np.array(tloc.year)
locmon=np.array(tloc.month)
locday=np.array(tloc.day)
# recreate start end post filtering
nstart1=np.full(icount,0)
nend1=np.full(icount,0)
# find where local day changes
nstart1=[i+1 for i in range(1,icount-1) if (JD[i+1]-JD[i])>jd_thr]
nstart1=np.insert(nstart1,0,0)
# reset inight now
inight=len(nstart1)
nend1=[nstart1[i]-1 for i in range(1,len(nstart1))]
nend1=np.append(nend1,icount-1)
#
endstart=np.sum(nend1+1-nstart1)-icount
if endstart != 0:
    print("Night mismatch: ",endstart)
#
#####################################
run_time = time.time()-start_time
print("+++ RUN time after filtering (sec): ",np.around(run_time,2))

start_time=time.time()
#if (site_number==3 or site_number==5 or site_number ==15 ): 
# some SQM files use UTC-MST=6, wrong for AZ
#    df=frame_sensor.copy()
#    df = pd.to_datetime(df.Tloc)
#    df = df - pd.Timedelta(hours=1)
#    frame_sensor.Tloc=df # now Tloc (and the rest of the timestamp) is correct
#
UTC=frame_sensor.UT
#UTC_strip=[str(UTC[i]).strip().replace("T"," ") for i in range(len(UTC))]
#print("UTC_strip: ",UTC_strip[:5])
UTC_strip = [
    (s if '.' in s else s + '.000')
    for s in [str(UTC[i]).split('+')[0].replace(' ', 'T') for i in range(len(UTC))]
]
t = Time(UTC_strip, format='isot', scale='utc', location=(tlong, tlat))
#UTCzeros=UTC_strip[0][-4:]
#if UTCzeros == ".000":
#    UTC_strip=[UTC_strip[i][:-4] for i in range(icount)]
#t = Time(UTC_strip, scale='utc', location=(tlong, tlat))
LST=t.sidereal_time('apparent').hour # agrees with Al within < 1 sec

#
if sensor_name == 'TESS1' : # special case
    Stempc = frame_sensor.Stempc
    Etempc=frame_sensor.Etempc
else:
    Etempc=frame_sensor.Etempc
#if sensor_name == 'SQM' :
#    volt=frame_sensor.volt
#    irec=frame_sensor.irec
#if sensor_name == 'SQM1':
#    volt=frame_sensor.Battery
#    wind=frame_sensor.Winds
if sensor_name == 'SQM2':
    counts=frame_sensor.counts
if sensor_name == 'TESS' :
    Stempc = frame_sensor.Stempc
#
#     Cloud Detection
#     Fit segments of the SQM data to a straight line
#     ndata is number of points used in fit
#     for 5 min data spacing
#     ndata = 19 means cloud free for 45min on either side of 
#     point for 1.5 hr total
print("Number of points in cloud detection =",ndata)
run_time = time.time()-start_time
print("+++ RUN time just before cloud filter (sec): ",np.around(run_time,2))
start_time = time.time() # time cloud filter
#
hndata = int((ndata-1)/2)
# Deal with NO data, indicated by <=0 values
# NOW only SQM>1 are included, skip this
#SQM_zero=np.where(SQM<=0)[0]
#for ii in SQM_zero:
#    if ii<icount-1:
#        SQM[ii]=(SQM[ii-1]+SQM[ii+1])/2
#    else:
#        SQM[ii]=SQM[ii-1]
#
#print("*** Averaged ",len(SQM_zero)," SQM values")
###
#  Moon Elevation Calculation
# USE astropy moon routine, in altmoon1
UTC_list=list(UTC)
moonalt=altmoon1(tlat,tlong,tele,UTC_list)
run_time = time.time()-start_time
print("+++ RUN time after moonalt (sec): ",np.around(run_time,2))

start_time=time.time()
# calculate MW altitude after discrimination for brightness limits,
#  sun, moon, clouds
#MWalt = altMW(tlat,tlong,tele,UTC_list)
#run_time = time.time()-start_time
#print("+++ RUN time after MWalt (sec): ",np.around(run_time,2))
#start_time=time.time()
#
# Determine the start and end points of astronomical twilight
# for each night, look for change from <sun_dark to >sun_dark
ii=0
nstart=np.full(inight,0)
nend=np.full(inight,0)
for i in nstart1:
    i2=int(nend1[ii]+1)
    i = int(i)
    if sunalt[i]< sun_dark:
        i1=next((j for j in range(i,i2) if sunalt[j]>sun_dark),i2-1)
        i3=next((j for j in range(i1,i2) if sunalt[j]<=sun_dark),i2-1)
    else:
        i1=next((j for j in range(i,i2) if sunalt[j]<=sun_dark),i2-1)
        i3=next((j for j in range(i1,i2) if sunalt[j]>sun_dark),i2-1)
    nstart[ii]=i1
    nend[ii]=i3
    ii+=1
#
nstart=np.array(nstart)
nend=np.array(nend)
nsparse=np.min(np.min(nend-nstart))
night_sparse=np.where(nend-nstart==nsparse)[0][0]
print("*** Sparsest night is No. ",night_sparse," with ",nsparse," readings")
#
# night counter: night number for each entry in each night
night_count=[i for i in range(inight)
             for j in range(int(nstart1[i]), int(nend1[i]) + 1)]
# calculate chisquared, with interpolation at beg, end of night
start_time=time.time()
#
chisquared = np.zeros(icount)
#
for ii in range(inight):
    ns=nstart1[ii]
    ne=nend1[ii]
    n1=int(ns)
    ne=int(ne)
    # Don't let end-fitting regions extend outside this night
    n2 = min(n1 + 2*ndata, ne)
    n3 = max(ne - 2*ndata, n2)

# low end, fit hndata points instead of full ndata
    chisquared[int(n1):int(n2)+1]= \
        [mycurve_fit(JD[nn:nn+hndata],SQM[nn:nn+hndata],hndata,2)#dark[nn]) 
            for nn in range(int(n1),int(n2)+1)]
# main, fit ndata points
    chisquared[int(n2)+1:int(n3)] = [mycurve_fit(JD[nn-hndata:nn+hndata],
        SQM[nn-hndata:nn+hndata],ndata,1)#dark[nn]) 
            for nn in range(int(n2)+1,int(n3))]
# high end, fit hndata points instead of full ndata
    chisquared[int(n3):int(ne)+1]=[mycurve_fit(JD[nn-hndata:nn],
        SQM[nn-hndata:nn],hndata,2)#dark[nn]) 
                         for nn in range(int(n3),int(ne)+1)]
#
run_time = time.time()-start_time
print("+++ RUN time after cloud filter (sec): ",np.around(run_time,2))
start_time=time.time()
#  Open the output file for writing
# create output file name from input file
# for influxDB
INFpath='DSNdata/INFLUX/'
if 'TESTING' in os.environ:
    if os.environ['TESTING']: 
        influx_file='/tmp/INF-TESTING.csv' # for testing
        print("Real influx file: ",INFpath + inf_file + ".csv")
else:
    influx_file=INFpath + inf_file + ".csv"
# for DSNdata BOX, to transfer to Box
box_file="DSNdata/BOX/"+ site_file[:idot]+".csv"
print("InfluxDB file name ",influx_file)
# write influxdb file header (only when creating a new file)
# If you process multiple years/ranges, we want to append to the same CSV rather than overwrite it.
influx_new_file = (not os.path.exists(influx_file)) or (os.path.getsize(influx_file) == 0)


# Ensure parent directory exists
_influx_dir = os.path.dirname(influx_file)
if _influx_dir:
    os.makedirs(_influx_dir, exist_ok=True)

if influx_new_file:
    ofile=open(influx_file,'w')
    _=ofile.write('#group,false,false,false,false,true,true\n')
    _=ofile.write('#datatype,string,long,dateTime:RFC3339,double,string,string\n')
    _=ofile.write('#default,,,,,,\n')
    ofile.close()
else:
    print("[INFO] Appending to existing Influx CSV:", influx_file)
# populate dataframe df
if sensor_name=="TESS":
    cols_df=['UTC','SQM','lum','chisquared','moonalt','LST','sunalt','Skytemp']
else:
    cols_df=['UTC','SQM','lum','chisquared','moonalt','LST','sunalt']
df=pd.DataFrame(columns=cols_df)
df.UTC=UTC_strip
df.UTC = [dt.strptime(str(df.UTC.iloc[i]).split('+')[0],
                      "%Y-%m-%dT%H:%M:%S.%f") for i in range(len(df))]
df["UTC"] = df.UTC.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
df.SQM=SQM
df.LST=np.array(LST)
# calculate radiance
lum=[fnwcm2sr*10**((mag_zero-SQM[ii])/2.5) for ii in range(icount)]
df.lum=lum
df.chisquared=chisquared
df.moonalt=moonalt
df.sunalt=sunalt
#
df.lum=np.around(df.lum,5)
df.chisquared=np.around(df.chisquared,5)
df.moonalt=np.around(df.moonalt,2)
df.LST=np.around(df.LST,5)
df.SQM=np.around(df.SQM,3)
df.sunalt=np.around(df.sunalt,3)
if sensor_name=="TESS":
    df.Skytemp=np.around(Stempc,2)
#print(df.head())
#
for second in ['SQM','lum','chisquared','moonalt']:
    df1=df[['UTC',second]]
    df1.insert(0,'','')
    df1.insert(0,'','',allow_duplicates=True)
    df1.insert(2,'table','',allow_duplicates=True)
    df1.rename(columns={'UTC':'_time'},inplace=True)
    df1.rename(columns={'UTC':'_time'},inplace=True)
    df1.rename(columns={second:'_value'},inplace=True)
    df1.insert(5,'_field','',allow_duplicates=True)
    df1.insert(6,'_measurement','',allow_duplicates=True)
    df1['_field']=second
    df1['_measurement']=inf_measurement
#
#   write header only for the first loop, when second=='SQM'
    df1.to_csv(influx_file,mode='a', header=(second=='SQM' and influx_new_file),index=False)
print(version," ",version_date," Wrote ",4*len(df1)," entries to ",influx_file)
#print(df.head())
#
# Save the data to an archive file for Box.
if os.path.exists("DSNdata/BOX/"):
    df_out = df.reindex(columns=cols_df)
    assert list(df_out.columns)==cols_df
    df_out.to_csv(box_file,mode='w',header=cols_df,index=False)
    print(version," ",version_date," Wrote ",len(df)," entries to ",
          box_file)
else:
    min_value = df['SQM'].min()
# Find the index of the minimum value in SQM
    min_index = df['SQM'].idxmin()
    print(" SQM min ",min_value)
    print(df.iloc[min_index])
    df.to_csv("/tmp/TESTING.csv",mode='w',header=cols_df,index=False)
    print(version," ",version_date," Wrote ",len(df)," entries to ",
          "/tmp/TESTING.csv")
# THE END
