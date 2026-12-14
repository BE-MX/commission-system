using System;
using System.Collections.Generic;

namespace ArkPrint
{
    internal sealed class Config
    {
        public string Url = "https://lan.leshine.cloud", Mode = "PRINTER", Carrier = "DHL", Printer = "";
        public string DeviceId = Guid.NewGuid().ToString("N"), DeviceName = Environment.MachineName;
        public bool Paused, HasServerKey, HasPrinterKey;
        public bool Server { get { return Mode == "SERVER" || Mode == "BOTH"; } }
        public bool Local { get { return Mode == "PRINTER" || Mode == "BOTH"; } }
    }

    internal sealed class Snapshot
    {
        public bool Sandbox;
        public List<DeviceRow> Devices = new List<DeviceRow>();
        public List<JobRow> Jobs = new List<JobRow>();
        public Dictionary<string, bool> Holds = new Dictionary<string, bool>();
        public string LocalError = "", LastContact = "", ServiceState = "";
    }

    internal sealed class DeviceRow
    {
        public string DeviceId { get; set; }
        public string DeviceName { get; set; }
        public string Role { get; set; }
        public string Printer { get; set; }
        public string Error { get; set; }
        public string LastSeen { get; set; }
        public bool Online { get; set; }
        public bool Assigned { get; set; }
        public bool Paused { get; set; }
    }

    internal sealed class JobRow
    {
        public long Id { get; set; }
        public string Carrier { get; set; }
        public string TrackingNo { get; set; }
        public string Printer { get; set; }
        public string Status { get; set; }
        public string Error { get; set; }
        public string CreatedAt { get; set; }
        public string UpdatedAt { get; set; }
        public string DeviceName { get; set; }
    }
}
