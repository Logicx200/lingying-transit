import {unzipSync,gunzipSync} from 'fflate';
import {fromBlob} from 'geotiff';
import proj4 from 'proj4';
import {VectorTile} from '@mapbox/vector-tile';
import Pbf from 'pbf';
self.Lib={unzipSync,gunzipSync,fromBlob,proj4,VectorTile,Pbf};
